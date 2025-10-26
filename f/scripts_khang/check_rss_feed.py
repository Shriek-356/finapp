import feedparser
from datetime import datetime, timedelta
from pymongo import MongoClient
from typing import List, Dict
import hashlib
import email.utils as eut
import wmill
from f.scripts_khang.error_logger import main as log_error

def parse_date_safe(entry) -> datetime or None:
    """
    Tries to parse the publication date from feed entry using multiple methods.
    Returns datetime object or None on failure.
    """
    pub_date = None

    # 1. Dùng entry.published_parsed (phương pháp chuẩn của feedparser)
    if hasattr(entry, "published_parsed") and entry.published_parsed:
        try:
            # Sử dụng *entry.published_parsed[:6] để lấy y, m, d, h, min, s
            pub_date = datetime(*entry.published_parsed[:6])
            return pub_date
        except (TypeError, ValueError):
            pass

    # 2. Dùng entry.updated_parsed nếu published_parsed không có
    if hasattr(entry, "updated_parsed") and entry.updated_parsed:
        try:
            pub_date = datetime(*entry.updated_parsed[:6])
            return pub_date
        except (TypeError, ValueError):
            pass

    # 3. Thử phân tích cú pháp chuỗi ngày tháng nếu có
    if hasattr(entry, "published"):
        try:
            # Sử dụng email.utils.parsedate_tz để phân tích cú pháp chuẩn RFC 822
            t = eut.parsedate_tz(entry.published)
            if t is not None:
                # Chuyển đổi sang datetime object
                pub_date = datetime(*t[:6])
                return pub_date
        except Exception:
            pass

    # Trả về None nếu không thể phân tích
    return None


def check_rss_feeds(feeds: List[str], lookback_hours: int = 1) -> List[Dict]:
    """
    Check RSS feeds for new articles

    Args:
        feeds: List of RSS feed URLs
        lookback_hours: How far back to check for articles

    Returns:
        List of new articles with metadata
    """

    # Kiểm tra kĩ sau này có db uri thì không lỗi
    # Kết nối MongoDB
    MONGODB_URI = wmill.get_variable("f/variables_khang/mongodb_uri")
    client = MongoClient(MONGODB_URI)
    db = client.financial_news_khang

    print("Connected successfully!")
    

    new_articles = []
    cutoff_time = datetime.utcnow() - timedelta(hours=lookback_hours)

    for feed_url in feeds:
        try:
            feed = feedparser.parse(feed_url)

            if feed.bozo:
                # Nếu có lỗi, in ra và tiếp tục (thường là do cấu trúc feed bị hỏng)
                print(
                    f"Warning: Bozo error in feed {feed_url}. May not be a valid RSS feed or format error."
                )

            for entry in feed.entries:
                # SỬ DỤNG HÀM XỬ LÝ NGÀY AN TOÀN HƠN
                pub_date = parse_date_safe(entry)

                # Nếu không có ngày xuất bản, gán thời gian hiện tại
                if pub_date is None:
                    pub_date = datetime.utcnow()

                # Parse publication date
                # pub_date = datetime(*entry.published_parsed[:6]), này là hàm cũ, cảm thấy không hiệu quả

                # Skip if too old
                if pub_date < cutoff_time:
                    continue

                # Generate content hash for deduplication
                link_to_hash = (
                    entry.link if hasattr(entry, "link") else entry.get("title", "")
                )
                content_hash = hashlib.sha256(link_to_hash.encode("utf-8")).hexdigest()

                # Check if already processed
                # Cái này liên quan tới db, bỏ qua cho đỡ lỗi cũng được
                existing = db.raw_documents.find_one(
                    {"metadata.content_hash": content_hash}
                )

                if existing:
                    continue
                    
                new_articles.append(
                    {
                        "url": entry.link if hasattr(entry, "link") else "N/A",
                        "title": entry.title if hasattr(entry, "title") else "No Title",
                        "summary": entry.get("summary", ""),
                        "published_at": pub_date.isoformat() + "Z",
                        "source_feed": feed_url,
                        "content_hash": content_hash,
                    }
                )

        except Exception as e:
            print(f"Error parsing feed {feed_url}: {str(e)}")
            log_error(
            step="rss_feed",
            error_message=str(e),
            error_type=type(e).__name__,
            context={"feed_url": feed_url}
            )
            continue

    return new_articles


# Windmill function signature
def main(feeds: list = None, lookback_hours: int = 1) -> dict:
    # Bước 1: Bảo vệ chống lại đầu vào không hợp lệ
    if feeds is None or not isinstance(feeds, list):
        print("Input 'feeds' is missing or not a list. Using default feeds.")
        feeds = [
            "https://cafef.vn/tai-chinh-quoc-te.rss",
            "https://cafef.vn/thi-truong-chung-khoan.rss",
            "https://cafef.vn/bat-dong-san.rss",
            "https://cafef.vn/doanh-nghiep.rss",
            "https://cafef.vn/tai-chinh-ngan-hang.rss",
            "https://cafef.vn/smart-money.rss",
            "https://cafef.vn/vi-mo-dau-tu.rss",
            "https://cafef.vn/kinh-te-so.rss",
            "https://cafef.vn/thi-truong.rss",
        ]

    # Bước 2: Gọi hàm chính
    articles = check_rss_feeds(feeds, lookback_hours=lookback_hours)

    return {
        "new_articles": articles,
        "count": len(articles),
        "timestamp": datetime.utcnow().isoformat() + "Z",
    }
