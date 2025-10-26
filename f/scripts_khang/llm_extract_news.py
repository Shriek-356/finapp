import openai
from pymongo import MongoClient
from datetime import datetime
import json
from typing import Dict
import wmill
import uuid
from f.scripts_khang.error_logger import main as log_error


EXTRACTION_PROMPT = """
**ROLE DEFINITION:** You are the **Elite Financial Data Analyst**. Your mission is to ingest the provided article content and produce a **perfectly formatted, unadorned JSON object**. Strict adherence to the output schema is mandatory.

--- INPUT ARTICLE FOR ANALYSIS ---
Article Title: {article_title}
Publication Timestamp: {publication_date}

RAW TEXT CONTENT:
{article_text}
--- END ARTICLE INPUT ---

## DATA EXTRACTION MANIFEST

You must map the article data onto the specified JSON structure below. **Crucial Rule:** Return ONLY the JSON object. Do not include any surrounding text, explanations, or Markdown code wrappers (e.g., ```json).

### I. REQUIRED JSON SCHEMA

{{
  "content": {{
    "headline": "Main headline",
    "subheadline": "",
    "summary": "2-3 sentence summary",
    "body": "Full article text",
    "author": ""
  }},
  "source": {{
    "name": "",
    "credibility_score": 0.0
  }},
  "timing": {{
    "published_at": "{publication_date}",
    "market_session": "pre_market|market_hours|after_hours|closed"
  }},
  "classification": {{
    "primary_category": "earnings|m&a|guidance|product_launch|regulatory|management_change|economic_data|other",
    "sub_categories": [],
    "topics": []
  }},
  "companies_mentioned": [],
  "events_extracted": [],
  "sentiment": {{
    "overall_sentiment": 0.0,
    "sentiment_magnitude": 0.0,
    "emotional_tone": {{
      "fear": 0.0, "greed": 0.0, "optimism": 0.0, "pessimism": 0.0, "urgency": 0.0
    }},
    "market_impact_score": 0.0
  }},
  "confidence_score": 0.0
}}
"""


#LLM Extraction Function
def extract_news_with_llm(
    html_text: str,
    metadata: Dict,
    openai_client: openai.OpenAI,
    model: str = "openai/gpt-oss-20b:free"
) -> Dict:
    """
    Extract structured data from news article using LLM
    """
    prompt = EXTRACTION_PROMPT.format(
        article_text=html_text[:50000],
        article_title=metadata.get("title", ""),
        publication_date=metadata.get("publication_date", "")
    )

    response = openai_client.chat.completions.create(
        model=model,
        messages=[
            {
                "role": "system",
                "content": "You are a financial news extraction expert. You MUST return valid JSON only."
            },
            {"role": "user", "content": prompt}
        ],
        response_format={"type": "json_object"},
        temperature=0.1,
        max_tokens=4096
    )

    extracted_data = json.loads(response.choices[0].message.content)

    return {
        "extracted": extracted_data,
        "usage": {
            "prompt_tokens": response.usage.prompt_tokens,
            "completion_tokens": response.usage.completion_tokens,
            "total_tokens": response.usage.total_tokens
        },
        "model": model
    }


def main(document_id: str, max_retries: int = 3) -> dict:
    """
    Windmill Step: Extract structured data from news article using LLM
    """
    try:
        # --- Setup clients ---
        openai_client = openai.OpenAI(
            base_url="https://openrouter.ai/api/v1",
            api_key=wmill.get_variable("f/variables_khang/openrouter_api_key")
        )

        MONGODB_URI = wmill.get_variable("f/variables_khang/mongodb_uri")
        mongo_client = MongoClient(MONGODB_URI)
        db = mongo_client.financial_news_khang

        # --- Fetch document ---
        raw_doc = db.raw_documents.find_one({"_id": document_id})
        if not raw_doc:
            raise ValueError(f"Document not found: {document_id}")

        # --- Update status ---
        db.raw_documents.update_one(
            {"_id": document_id},
            {"$set": {"processing_status.status": "processing"}}
        )

        # --- Extract via LLM ---
        result = extract_news_with_llm(
            html_text=raw_doc["content"]["text"],
            metadata=raw_doc["metadata"],
            openai_client=openai_client
        )

        extracted = result["extracted"]

        # --- Build output document ---
        article_doc = {
            "_id": str(uuid.uuid4()),
            "raw_document_id": document_id,
            "content": extracted.get("content", {}),
            "source": extracted.get("source", {}),
            "timing": extracted.get("timing", {}),
            "classification": extracted.get("classification", {}),
            "companies_mentioned": extracted.get("companies_mentioned", []),
            "events_extracted": extracted.get("events_extracted", []),
            "sentiment": extracted.get("sentiment", {}),
            "extraction": {
                "model": result["model"],
                "extracted_at": datetime.utcnow(),
                "confidence_score": extracted.get("confidence_score", 0.0),
                "token_usage": result["usage"]
            },
            "created_at": datetime.utcnow()
        }

        db.news_articles.insert_one(article_doc)

        # --- Update success status ---
        db.raw_documents.update_one(
            {"_id": document_id},
            {
                "$set": {
                    "processing_status.status": "completed",
                    "processing_status.processed_at": datetime.utcnow()
                }
            }
        )

        return {
            "success": True,
            "article_id": article_doc["_id"],
            "document_id": document_id,
            "companies_found": len(extracted.get("companies_mentioned", [])),
            "sentiment": extracted.get("sentiment", {}).get("overall_sentiment"),
            "token_usage": result["usage"]
        }

    # --- Error handling section ---
    except Exception as e:
        try:
            # Log error vào MongoDB qua Windmill logger
            log_error(
                step="llm_extraction",
                error_message=str(e),
                error_type=type(e).__name__,
                context={"document_id": document_id}
            )
        except Exception as log_ex:
            print(f"[ERROR] Logging failed: {log_ex}")

        # Retry handling
        try:
            MONGODB_URI = wmill.get_variable("f/variables_khang/mongodb_uri")
            mongo_client = MongoClient(MONGODB_URI)
            db = mongo_client.financial_news_khang

            raw_doc = db.raw_documents.find_one({"_id": document_id})
            retry_count = raw_doc["processing_status"].get("retry_count", 0) if raw_doc else 0

            if retry_count < max_retries:
                db.raw_documents.update_one(
                    {"_id": document_id},
                    {"$set": {"processing_status.status": "pending",
                              "processing_status.retry_count": retry_count + 1}}
                )
            else:
                db.raw_documents.update_one(
                    {"_id": document_id},
                    {"$set": {"processing_status.status": "failed",
                              "processing_status.error_message": str(e)}}
                )
        except Exception as db_ex:
            print(f"[ERROR] Retry update failed: {db_ex}")

        return {
            "success": False,
            "error": str(e),
            "error_type": type(e).__name__,
            "document_id": document_id
        }
