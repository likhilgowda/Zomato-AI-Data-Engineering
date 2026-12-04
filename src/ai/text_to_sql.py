"""Safe Text-to-SQL engine over Snowflake GOLD tables (with Demo Mode support).

Loads the GOLD layer schema, uses GPT-4o-mini to generate read-only Snowflake
SELECT queries (blocking DELETE/UPDATE/DROP/INSERT/ALTER/TRUNCATE/CREATE/MERGE),
executes safely, and returns both the generated SQL and resulting DataFrame.
"""

from __future__ import annotations

import argparse
import logging
import re
from typing import Any

import pandas as pd
import sqlparse
from openai import APIConnectionError, APIError, OpenAI, RateLimitError

from src.utils.config import Settings, get_settings
from src.utils.snowflake_conn import run_query

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

EXAMPLE_QUESTIONS: list[str] = [
    "Show top 10 rated restaurants in Delhi",
    "Which cities have the highest average cost for two and best ratings?",
    "Find top 10 Biryani restaurants in Bangalore with online delivery",
    "What are the top 10 cuisines by average rating?",
    "Show restaurants with negative AI sentiment in Mumbai",
]

GOLD_SCHEMA_PROMPT = """
Database: ZOMATO_DB, Schema: GOLD

Tables & Columns:
1. ZOMATO_DB.GOLD.DIM_RESTAURANTS
   - restaurant_id (VARCHAR)
   - name (VARCHAR)
   - city (VARCHAR: Bangalore, Delhi, Mumbai, Hyderabad, Pune, Chennai, Kolkata, Jaipur)
   - locality (VARCHAR)
   - cuisines (VARCHAR, comma-separated)
   - primary_cuisine (VARCHAR)
   - avg_cost_for_two (NUMBER)
   - rating (NUMBER, 0.0-5.0)
   - votes (NUMBER)
   - price_range (NUMBER: 1=Budget, 2=Moderate, 3=Upscale, 4=Fine Dining)
   - has_online_delivery (BOOLEAN / 0 or 1)
   - has_table_booking (BOOLEAN / 0 or 1)
   - avg_review_rating (NUMBER)
   - review_count (NUMBER)
   - rating_tier (VARCHAR)
   - cost_bucket (VARCHAR)

2. ZOMATO_DB.GOLD.FCT_REVIEWS
   - review_id (VARCHAR)
   - restaurant_id (VARCHAR)
   - restaurant_name (VARCHAR)
   - city (VARCHAR)
   - primary_cuisine (VARCHAR)
   - price_range (NUMBER)
   - user_name (VARCHAR)
   - review_text (VARCHAR)
   - review_length (NUMBER)
   - rating (NUMBER 1-5)
   - review_date (DATE / YYYY-MM-DD)
   - sentiment_label (VARCHAR: positive, mixed, negative)

3. ZOMATO_DB.GOLD.MART_TOP_CUISINES
   - cuisine (VARCHAR)
   - restaurant_count (NUMBER)
   - avg_rating (NUMBER)
   - avg_cost_for_two (NUMBER)
   - total_votes (NUMBER)
   - total_reviews (NUMBER)

4. ZOMATO_DB.GOLD.MART_CITY_PERFORMANCE
   - city (VARCHAR)
   - restaurant_count (NUMBER)
   - avg_cost_for_two (NUMBER)
   - avg_rating (NUMBER)
   - total_votes (NUMBER)
   - total_reviews (NUMBER)
   - online_delivery_pct (NUMBER)
   - table_booking_pct (NUMBER)

5. ZOMATO_DB.GOLD.RESTAURANT_AI_INSIGHTS
   - restaurant_id (VARCHAR)
   - restaurant_name (VARCHAR)
   - city (VARCHAR)
   - sentiment (VARCHAR: positive, mixed, negative)
   - sentiment_score (FLOAT 0-1)
   - key_themes (VARCHAR JSON array)
   - summary (VARCHAR)
   - price_perception (VARCHAR: cheap, fair, expensive)
   - service_quality (VARCHAR: good, average, poor)
""".strip()

_FORBIDDEN_KEYWORDS = (
    "DELETE", "UPDATE", "DROP", "INSERT", "ALTER", "TRUNCATE",
    "CREATE", "MERGE", "REPLACE", "GRANT", "REVOKE", "CALL",
    "EXEC", "EXECUTE", "COPY", "PUT", "GET", "ATTACH", "PRAGMA",
)


class UnsafeSQLError(ValueError):
    """Raised when generated or supplied SQL violates read-only SELECT policy."""


def _strip_code_fences(raw_sql: str) -> str:
    cleaned = raw_sql.strip()
    cleaned = re.sub(r"^```(?:sql)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def validate_read_only_sql(raw_sql: str) -> str:
    """Ensure SQL is a single, read-only SELECT or WITH...SELECT statement."""
    sql = _strip_code_fences(raw_sql)
    if not sql:
        raise UnsafeSQLError("Generated SQL query was empty.")

    # Reject multiple statements separated by semicolons
    statements = [s for s in sqlparse.split(sql) if s.strip() and s.strip() != ";"]
    if len(statements) != 1:
        raise UnsafeSQLError("Only a single SELECT statement is permitted.")

    sql = statements[0].rstrip(";").strip()
    parsed = sqlparse.parse(sql)
    if not parsed:
        raise UnsafeSQLError("Could not parse SQL statement.")

    stmt_type = parsed[0].get_type()
    first_token = sql.lstrip().split()[0].upper()
    if stmt_type != "SELECT" and first_token not in {"SELECT", "WITH"}:
        raise UnsafeSQLError(f"Only SELECT queries are allowed (got {first_token}).")

    # Strip string literals before checking forbidden keywords
    sql_no_strings = re.sub(r"'[^']*'", "''", sql)
    for kw in _FORBIDDEN_KEYWORDS:
        if re.search(rf"\b{kw}\b", sql_no_strings, flags=re.IGNORECASE):
            raise UnsafeSQLError(f"Forbidden SQL keyword detected: {kw}")

    return sql


def _demo_generate_sql(question: str) -> str:
    """Deterministic NL-to-SQL translator for DEMO MODE covering analytical intents."""
    q = question.lower().strip()

    cities = ["bangalore", "delhi", "mumbai", "hyderabad", "pune", "chennai", "kolkata", "jaipur"]
    cuisines = [
        "biryani", "north indian", "south indian", "chinese", "italian",
        "continental", "cafe", "desserts", "mughlai", "street food",
        "fast food", "thai", "japanese", "seafood", "bakery", "pizza", "bbq",
    ]
    matched_city = next((c.title() for c in cities if c in q), None)
    matched_cuisine = next((c.title() for c in cuisines if c in q), None)

    limit_match = re.search(r"\btop\s+(\d+)\b", q)
    limit = int(limit_match.group(1)) if limit_match else 10
    limit = max(1, min(100, limit))

    if "cuisine" in q and ("top" in q or "best" in q or "average" in q or "count" in q):
        return (
            "SELECT cuisine, restaurant_count, avg_rating, avg_cost_for_two, total_votes, total_reviews "
            "FROM ZOMATO_DB.GOLD.MART_TOP_CUISINES "
            "ORDER BY avg_rating DESC, restaurant_count DESC "
            f"LIMIT {limit}"
        )

    if ("city" in q or "cities" in q) and ("cost" in q or "rating" in q or "performance" in q or "count" in q):
        return (
            "SELECT city, restaurant_count, avg_cost_for_two, avg_rating, online_delivery_pct, table_booking_pct "
            "FROM ZOMATO_DB.GOLD.MART_CITY_PERFORMANCE "
            "ORDER BY avg_rating DESC, avg_cost_for_two DESC"
        )

    if any(w in q for w in ("sentiment", "ai", "theme", "price_perception", "expensive", "service_quality", "negative", "positive", "mixed")):
        where_parts: list[str] = []
        if matched_city:
            where_parts.append(f"city = '{matched_city}'")
        for sent in ("negative", "positive", "mixed"):
            if sent in q:
                where_parts.append(f"sentiment = '{sent}'")
                break
        for pp in ("expensive", "cheap", "fair"):
            if pp in q:
                where_parts.append(f"price_perception = '{pp}'")
                break
        where_sql = ("WHERE " + " AND ".join(where_parts) + " ") if where_parts else ""
        return (
            "SELECT restaurant_id, restaurant_name, city, sentiment, sentiment_score, "
            "price_perception, service_quality, summary "
            "FROM ZOMATO_DB.GOLD.RESTAURANT_AI_INSIGHTS "
            f"{where_sql}"
            "ORDER BY sentiment_score ASC "
            f"LIMIT {limit}"
        )

    if "review" in q and ("worst" in q or "lowest" in q or "recent" in q or "latest" in q):
        where_parts = [f"city = '{matched_city}'"] if matched_city else []
        where_sql = ("WHERE " + " AND ".join(where_parts) + " ") if where_parts else ""
        order = "rating ASC, review_date DESC" if ("worst" in q or "lowest" in q) else "review_date DESC"
        return (
            "SELECT review_id, restaurant_name, city, primary_cuisine, rating, review_date, review_text "
            "FROM ZOMATO_DB.GOLD.FCT_REVIEWS "
            f"{where_sql}"
            f"ORDER BY {order} "
            f"LIMIT {limit}"
        )

    # Default: query DIM_RESTAURANTS with extracted filters
    filters: list[str] = []
    if matched_city:
        filters.append(f"city = '{matched_city}'")
    if matched_cuisine:
        filters.append(f"cuisines ILIKE '%{matched_cuisine}%'")
    if "online delivery" in q or "delivery" in q:
        filters.append("has_online_delivery = 1")
    if "table booking" in q or "booking" in q:
        filters.append("has_table_booking = 1")
    if "budget" in q or "cheap" in q:
        filters.append("price_range = 1")
    elif "fine dining" in q or "expensive" in q:
        filters.append("price_range >= 3")

    where_sql = ("WHERE " + " AND ".join(filters) + " ") if filters else ""
    return (
        "SELECT restaurant_id, name, city, locality, cuisines, avg_cost_for_two, rating, votes, price_range "
        "FROM ZOMATO_DB.GOLD.DIM_RESTAURANTS "
        f"{where_sql}"
        "ORDER BY rating DESC, votes DESC "
        f"LIMIT {limit}"
    )


def natural_language_to_sql(
    question: str,
    execute: bool = True,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Convert a natural-language question into safe Snowflake SQL and execute it."""
    cfg = settings or get_settings()
    provider = cfg.active_llm_provider

    warning: str | None = None
    if provider in {"groq", "openai"}:
        client = (
            OpenAI(api_key=cfg.groq_api_key, base_url=cfg.groq_base_url, max_retries=1)
            if provider == "groq"
            else OpenAI(api_key=cfg.openai_api_key, max_retries=1)
        )
        try:
            resp = client.chat.completions.create(
                model=cfg.active_chat_model,
                temperature=0.0,
                max_tokens=1024,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are an expert Snowflake SQL analyst. "
                            "Generate ONLY a single valid Snowflake SELECT query (no markdown, no explanation, "
                            "no DML/DDL). Use standard ANSI SQL compatible with Snowflake (avoid proprietary "
                            "functions unless necessary, use LIKE/ILIKE, and limit results with LIMIT). "
                            "Use the exact table and column names below.\n\n"
                            f"{GOLD_SCHEMA_PROMPT}"
                        ),
                    },
                    {"role": "user", "content": question},
                ],
            )
            raw_sql = resp.choices[0].message.content or ""
            mode = provider
        except (RateLimitError, APIConnectionError, APIError) as exc:
            logger.warning("Text-to-SQL LLM call failed (%s); falling back to local SQL generator.", exc)
            raw_sql = _demo_generate_sql(question)
            mode = "demo_fallback"
            warning = "Live LLM rate limit reached; generated query using local SQL translator."
    else:
        raw_sql = _demo_generate_sql(question)
        mode = "demo"

    safe_sql = validate_read_only_sql(raw_sql)
    df = pd.DataFrame()
    error: str | None = None

    if execute:
        try:
            df = run_query(safe_sql, settings=cfg)
        except Exception as exc:
            logger.error("SQL execution failed: %s", exc)
            error = str(exc)

    return {
        "question": question,
        "sql": safe_sql,
        "dataframe": df,
        "row_count": len(df),
        "mode": mode,
        "warning": warning,
        "error": error,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Text-to-SQL over Zomato GOLD tables.")
    parser.add_argument("--question", type=str, default=EXAMPLE_QUESTIONS[0])
    args = parser.parse_args()
    result = natural_language_to_sql(args.question)
    print("Generated SQL:\n", result["sql"])
    print("\nResult:\n", result["dataframe"].head(10))


if __name__ == "__main__":
    main()
