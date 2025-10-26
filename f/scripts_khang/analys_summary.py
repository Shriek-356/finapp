from pymongo import MongoClient
from datetime import datetime, timedelta
from collections import Counter, defaultdict
import wmill

def main(period: str = "daily") -> dict:
    """
    Summarize articles in MongoDB for a given period:
    - daily: last 24h
    - weekly: last 7 days
    - monthly: last 30 days
    """

    MONGODB_URI = wmill.get_variable("f/variables_khang/mongodb_uri")
    client = MongoClient(MONGODB_URI)
    db = client.financial_news_khang

    #  Xác định khoảng thời gian
    now = datetime.utcnow()
    if period == "daily":
        start = now - timedelta(days=1)
    elif period == "weekly":
        start = now - timedelta(days=7)
    elif period == "monthly":
        start = now - timedelta(days=30)
    else:
        raise ValueError("Invalid period")

    #Truy vấn dữ liệu
    articles = list(db.news_articles.find(
        {"created_at": {"$gte": start, "$lte": now}},
        {
            "_id": 1,
            "content.headline": 1,
            "sentiment.overall_sentiment": 1,
            "timing.published_at": 1,
            "companies_mentioned.company_name": 1
        }
    ))

    total_articles = len(articles)
    if total_articles == 0:
        return {
            "success": True,
            "message": "No data in this period",
            "period": period,
            "time_range": {"start": start, "end": now}
        }

    #4. Đếm số lượng bài theo giờ
    hour_counts = Counter()
    day_counts = Counter()

    for a in articles:
        published_at = a.get("timing", {}).get("published_at")
        if published_at:
            try:
                dt = datetime.fromisoformat(published_at)
                hour_counts[dt.hour] += 1
                day_counts[dt.strftime("%A")] += 1
            except Exception:
                continue

    top_hour = max(hour_counts, key=hour_counts.get)
    top_day = max(day_counts, key=day_counts.get)

    #Tính trung bình sentiment
    sentiments = [
        a.get("sentiment", {}).get("overall_sentiment", 0)
        for a in articles if "sentiment" in a
    ]
    avg_sentiment = round(sum(sentiments) / len(sentiments), 2) if sentiments else 0

    #Thống kê công ty
    company_counts = Counter()
    for a in articles:
        for c in a.get("companies_mentioned", []):
            company_counts[c.get("company_name", "Unknown")] += 1

    top_companies = company_counts.most_common(5)

    
    return {
        "success": True,
        "period": period,
        "time_range": {"start": start, "end": now},
        "total_articles": total_articles,
        "avg_sentiment": avg_sentiment,
        "top_companies": [
            {"company": c, "count": n} for c, n in top_companies
        ],
        "hour_distribution": dict(sorted(hour_counts.items())),
        "most_active_hour": top_hour,
        "most_active_day": top_day
    }
