
from datetime import datetime
from pymongo import MongoClient
import uuid
import wmill

def main(step: str, error_message: str, error_type: str = "UnknownError", context: dict = None):
    """
    Ghi log lỗi vào MongoDB (collection: error_logs)
    """
    try:
        # Lấy MongoDB URI từ biến Windmill
        MONGODB_URI = wmill.get_variable("f/variables_khang/mongodb_uri")
        client = MongoClient(MONGODB_URI)
        db = client.financial_news_khang

        log_doc = {
            "_id": str(uuid.uuid4()),
            "step": step,
            "error_type": error_type,
            "error_message": error_message,
            "context": context or {},
            "created_at": datetime.utcnow(),
            "resolved": False
        }

        db.error_logs.insert_one(log_doc)#Thêm vào collection
        print(f"[Windmill ErrorLog] Saved error for step={step}")
        return {"success": True, "error_id": log_doc["_id"]}

    except Exception as e:
        print(f"[Windmill ErrorLog FAILED] {e}")
        return {"success": False, "error": str(e)}
