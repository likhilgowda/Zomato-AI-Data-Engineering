"""LLM Review Enrichment Pipeline (OpenAI GPT-4o-mini + Demo Mode fallback).

For each restaurant in GOLD.DIM_RESTAURANTS:
- Selects up to the top 5 reviews from GOLD.FCT_REVIEWS
- Extracts structured JSON insights via GPT-4o-mini:
  {
    "sentiment": "positive|negative|mixed",
    "sentiment_score": 0.0-1.0,
    "key_themes": ["tag1", "tag2", "tag3"],
    "summary": "1 line summary",
    "price_perception": "cheap|fair|expensive",
    "service_quality": "good|average|poor"
  }
- Persists insights into Snowflake GOLD.RESTAURANT_AI_INSIGHTS (and local cache).
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import time
from datetime import datetime, timezone
from typing import Any

import pandas as pd
from openai import APIConnectionError, APIError, InternalServerError, OpenAI, RateLimitError
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from src.utils.config import Settings, get_settings
from src.utils.snowflake_conn import (
    ensure_demo_warehouse,
    fetch_gold_table,
    get_snowflake_connection,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

_THEME_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Flavorful Food": ("perfection", "flavor", "tasty", "delicious", "bursting", "fresh", "stole the show"),
    "Fast Service": ("prompt", "fast", "attentive", "quick"),
    "Slow Service": ("slow", "wait", "50 minutes", "distracted", "forgot"),
    "Great Ambiance": ("vibes", "ambiance", "cozy", "seating", "playlist", "relaxed"),
    "Value for Money": ("worth", "reasonably priced", "generous", "portions"),
    "Overpriced": ("overpriced", "justified", "small for the price"),
    "Clean Delivery": ("packaging", "spill-proof", "on time"),
    "Food Temperature": ("piping hot", "cold", "lukewarm", "soggy"),
    "Inconsistent Quality": ("salty", "underwhelming", "standard", "consistency"),
}


def _validate_insight_payload(payload: Any) -> dict[str, Any]:
    """Normalize and validate LLM JSON output against the target schema."""
    if isinstance(payload, list):
        payload = next((item for item in payload if isinstance(item, dict)), {})
    if not isinstance(payload, dict):
        payload = {}

    sentiment = str(payload.get("sentiment", "mixed")).strip().lower()
    if sentiment not in {"positive", "negative", "mixed"}:
        sentiment = "mixed"

    try:
        score = float(payload.get("sentiment_score", 0.5))
    except (TypeError, ValueError):
        score = 0.5
    score = round(max(0.0, min(1.0, score)), 3)

    raw_themes = payload.get("key_themes", [])
    if isinstance(raw_themes, str):
        raw_themes = [t.strip() for t in raw_themes.split(",") if t.strip()]
    themes = [str(t).strip() for t in raw_themes if str(t).strip()][:3]
    while len(themes) < 3:
        themes.append("Dining Experience")

    summary = str(payload.get("summary", "Consistent local dining option with varied guest feedback.")).strip()
    summary = " ".join(summary.split())[:300]

    price_p = str(payload.get("price_perception", "fair")).strip().lower()
    if price_p not in {"cheap", "fair", "expensive"}:
        price_p = "fair"

    service_q = str(payload.get("service_quality", "average")).strip().lower()
    if service_q not in {"good", "average", "poor"}:
        service_q = "average"

    return {
        "sentiment": sentiment,
        "sentiment_score": score,
        "key_themes": themes,
        "summary": summary,
        "price_perception": price_p,
        "service_quality": service_q,
    }


def _demo_analyze_restaurant(
    restaurant_row: pd.Series,
    reviews_df: pd.DataFrame,
) -> dict[str, Any]:
    """Deterministic NLP heuristic analyzer over actual reviews for DEMO MODE."""
    name = str(restaurant_row.get("name", "This restaurant"))
    city = str(restaurant_row.get("city", ""))
    cuisine = str(restaurant_row.get("primary_cuisine", "Multi-Cuisine"))
    price_range = int(restaurant_row.get("price_range", 2) or 2)
    base_rating = float(restaurant_row.get("rating", 3.8) or 3.8)

    if reviews_df.empty:
        combined_text = ""
        avg_rev_rating = base_rating
    else:
        combined_text = " ".join(reviews_df["review_text"].astype(str).tolist()).lower()
        avg_rev_rating = float(reviews_df["rating"].mean())

    sentiment_score = round(max(0.05, min(0.98, (avg_rev_rating - 1.0) / 4.0)), 3)
    if avg_rev_rating >= 3.8:
        sentiment = "positive"
    elif avg_rev_rating <= 2.6:
        sentiment = "negative"
    else:
        sentiment = "mixed"

    matched_themes: list[str] = []
    for theme, kws in _THEME_KEYWORDS.items():
        if any(kw in combined_text for kw in kws):
            matched_themes.append(theme)
    if not matched_themes:
        matched_themes = [f"{cuisine} Flavors", "Neighborhood Spot", "Guest Service"]
    matched_themes = (matched_themes + [f"{cuisine} Menu", "Portion Size", "Value"])[:3]

    if "overpriced" in combined_text or (price_range >= 4 and avg_rev_rating < 3.6):
        price_perception = "expensive"
    elif price_range == 1 or "reasonably priced" in combined_text or "worth" in combined_text:
        price_perception = "cheap" if price_range == 1 else "fair"
    elif price_range >= 3 and avg_rev_rating < 3.8:
        price_perception = "expensive"
    else:
        price_perception = "fair"

    if any(w in combined_text for w in ("slow", "forgot", "distracted", "50 minutes")) and avg_rev_rating < 3.2:
        service_quality = "poor"
    elif any(w in combined_text for w in ("attentive", "prompt")) or avg_rev_rating >= 4.0:
        service_quality = "good"
    else:
        service_quality = "average"

    tone = (
        "Praised for standout flavors and welcoming service"
        if sentiment == "positive"
        else "Flagged for inconsistent dishes and slow wait times"
        if sentiment == "negative"
        else "Appreciated for signature dishes despite occasional wait-time hiccups"
    )
    summary = f"{name} ({city}) is a {cuisine} spot {tone.lower()}."

    return _validate_insight_payload(
        {
            "sentiment": sentiment,
            "sentiment_score": sentiment_score,
            "key_themes": matched_themes,
            "summary": summary,
            "price_perception": price_perception,
            "service_quality": service_quality,
        }
    )


@retry(
    retry=retry_if_exception_type((RateLimitError, APIConnectionError, InternalServerError)),
    wait=wait_exponential(multiplier=1, min=1, max=4),
    stop=stop_after_attempt(2),
    reraise=True,
)
def _call_openai_enrichment(
    client: OpenAI,
    model: str,
    restaurant_row: pd.Series,
    reviews_df: pd.DataFrame,
) -> dict[str, Any]:
    """Call GPT-4o-mini with compact prompt and strict JSON output."""
    review_lines = [
        f"[{int(r['rating'])}/5] {str(r['review_text'])[:240]}"
        for _, r in reviews_df.iterrows()
    ]
    reviews_block = "\n".join(review_lines) if review_lines else "No written reviews available."

    prompt = (
        f"Restaurant: {restaurant_row['name']} | City: {restaurant_row['city']} | "
        f"Cuisines: {restaurant_row['cuisines']} | CostForTwo: INR {restaurant_row['avg_cost_for_two']} | "
        f"AvgRating: {restaurant_row['rating']}\n"
        f"Top Reviews:\n{reviews_block}\n\n"
        "Return strict JSON with keys: "
        "sentiment ('positive'|'negative'|'mixed'), "
        "sentiment_score (float 0..1), "
        "key_themes (array of exactly 3 short tags), "
        "summary (1 concise sentence), "
        "price_perception ('cheap'|'fair'|'expensive'), "
        "service_quality ('good'|'average'|'poor')."
    )

    resp = client.chat.completions.create(
        model=model,
        temperature=0.1,
        max_tokens=1024,
        response_format={"type": "json_object"},
        messages=[
            {
                "role": "system",
                "content": "You are a concise restaurant review analyst. Output a single valid JSON object only, with no markdown fences or extra text.",
            },
            {"role": "user", "content": prompt},
        ],
    )
    content = (resp.choices[0].message.content or "{}").strip()
    if content.startswith("```"):
        content = content.strip("`").lstrip("json").strip()
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        start = content.find("{")
        end = content.rfind("}")
        parsed = json.loads(content[start : end + 1]) if start != -1 and end > start else {}
    return _validate_insight_payload(parsed)


def _save_insights_to_local(insights_df: pd.DataFrame, settings: Settings) -> None:
    """Upsert AI insights to local CSV and Demo SQLite GOLD table."""
    csv_path = settings.demo_data_dir / "restaurant_ai_insights.csv"
    if csv_path.exists():
        existing = pd.read_csv(csv_path)
        combined = pd.concat([existing, insights_df], ignore_index=True)
        combined = combined.drop_duplicates(subset=["restaurant_id"], keep="last")
    else:
        combined = insights_df
    combined.to_csv(csv_path, index=False)

    db_path = ensure_demo_warehouse(settings)
    rows = [
        (
            r["restaurant_id"],
            r["restaurant_name"],
            r["city"],
            r["sentiment"],
            float(r["sentiment_score"]),
            r["key_themes"],
            r["summary"],
            r["price_perception"],
            r["service_quality"],
            r["model_used"],
            r["updated_at"],
        )
        for _, r in insights_df.iterrows()
    ]
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_ai_restaurant_id ON RESTAURANT_AI_INSIGHTS (restaurant_id)"
        )
        conn.executemany(
            """
            INSERT OR REPLACE INTO RESTAURANT_AI_INSIGHTS (
                restaurant_id, restaurant_name, city, sentiment, sentiment_score,
                key_themes, summary, price_perception, service_quality, model_used, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        conn.commit()
    logger.info("Upserted %d AI insights locally (%d total) -> %s", len(insights_df), len(combined), csv_path)


def _save_insights_to_snowflake(insights_df: pd.DataFrame, settings: Settings) -> None:
    """Upsert AI insights into Snowflake GOLD.RESTAURANT_AI_INSIGHTS."""
    target_table = f"{settings.snowflake_database}.GOLD.RESTAURANT_AI_INSIGHTS"
    staging_table = f"{settings.snowflake_database}.GOLD.RESTAURANT_AI_INSIGHTS_STAGE"

    rows = [
        (
            r["restaurant_id"],
            r["restaurant_name"],
            r["city"],
            r["sentiment"],
            float(r["sentiment_score"]),
            r["key_themes"],
            r["summary"],
            r["price_perception"],
            r["service_quality"],
            r["model_used"],
            r["updated_at"],
        )
        for _, r in insights_df.iterrows()
    ]

    with get_snowflake_connection(settings) as conn:
        cur = conn.cursor()
        try:
            cur.execute(
                f"""
                CREATE TEMPORARY TABLE {staging_table} (
                    restaurant_id VARCHAR(32),
                    restaurant_name VARCHAR(500),
                    city VARCHAR(120),
                    sentiment VARCHAR(32),
                    sentiment_score FLOAT,
                    key_themes VARCHAR(1000),
                    summary VARCHAR(2000),
                    price_perception VARCHAR(32),
                    service_quality VARCHAR(32),
                    model_used VARCHAR(64),
                    updated_at TIMESTAMP_NTZ
                )
                """
            )
            cur.executemany(
                f"""
                INSERT INTO {staging_table} (
                    restaurant_id, restaurant_name, city, sentiment, sentiment_score,
                    key_themes, summary, price_perception, service_quality, model_used, updated_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                rows,
            )
            cur.execute(
                f"""
                MERGE INTO {target_table} AS tgt
                USING {staging_table} AS src
                ON tgt.restaurant_id = src.restaurant_id
                WHEN MATCHED THEN UPDATE SET
                    tgt.restaurant_name = src.restaurant_name,
                    tgt.city = src.city,
                    tgt.sentiment = src.sentiment,
                    tgt.sentiment_score = src.sentiment_score,
                    tgt.key_themes = src.key_themes,
                    tgt.summary = src.summary,
                    tgt.price_perception = src.price_perception,
                    tgt.service_quality = src.service_quality,
                    tgt.model_used = src.model_used,
                    tgt.updated_at = src.updated_at
                WHEN NOT MATCHED THEN INSERT (
                    restaurant_id, restaurant_name, city, sentiment, sentiment_score,
                    key_themes, summary, price_perception, service_quality, model_used, updated_at
                ) VALUES (
                    src.restaurant_id, src.restaurant_name, src.city, src.sentiment, src.sentiment_score,
                    src.key_themes, src.summary, src.price_perception, src.service_quality, src.model_used, src.updated_at
                )
                """
            )
            conn.commit()
            logger.info("Merged %d rows into Snowflake %s", len(rows), target_table)
        finally:
            cur.close()


def run_llm_enrichment(
    limit: int | None = None,
    batch_size: int = 50,
    settings: Settings | None = None,
    force_demo: bool = False,
    delay_seconds: float = 1.0,
) -> pd.DataFrame:
    """Run review-level LLM enrichment and persist to GOLD.RESTAURANT_AI_INSIGHTS."""
    cfg = settings or get_settings()
    restaurants_df = fetch_gold_table("DIM_RESTAURANTS", settings=cfg)
    reviews_df = fetch_gold_table("FCT_REVIEWS", settings=cfg)

    if limit is not None and limit > 0:
        restaurants_df = restaurants_df.head(limit).copy()

    # Pre-group top 5 reviews per restaurant ordered by recency and rating
    reviews_sorted = reviews_df.sort_values(
        ["restaurant_id", "review_date", "rating"],
        ascending=[True, False, False],
    )
    top_reviews_map: dict[str, pd.DataFrame] = {
        rid: grp.head(5) for rid, grp in reviews_sorted.groupby("restaurant_id", sort=False)
    }

    provider = "demo" if force_demo else cfg.active_llm_provider
    client: OpenAI | None = None
    if provider == "groq":
        client = OpenAI(api_key=cfg.groq_api_key, base_url=cfg.groq_base_url)
    elif provider == "openai":
        client = OpenAI(api_key=cfg.openai_api_key)

    model_label = "demo-heuristic-v1" if force_demo else cfg.active_chat_model
    use_llm = client is not None

    if not use_llm:
        logger.info("Running deterministic local review NLP enrichment for %d restaurants.", len(restaurants_df))
    else:
        logger.info("Running %s (%s) enrichment for %d restaurants", provider.upper(), model_label, len(restaurants_df))

    records: list[dict[str, Any]] = []
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    total = len(restaurants_df)
    rate_limited = False

    for idx, (_, rest_row) in enumerate(restaurants_df.iterrows(), start=1):
        rid = str(rest_row["restaurant_id"])
        rest_reviews = top_reviews_map.get(rid, pd.DataFrame())
        row_model_label = model_label

        if use_llm and client is not None and not rate_limited:
            try:
                insight = _call_openai_enrichment(client, model_label, rest_row, rest_reviews)
                if delay_seconds > 0 and idx < total:
                    time.sleep(delay_seconds)
            except (RateLimitError, APIConnectionError, APIError) as exc:
                logger.warning(
                    "LLM API rate-limited/unavailable after %d calls (%s). "
                    "Switching remaining items in batch to local NLP fallback.",
                    idx,
                    exc,
                )
                rate_limited = True
                insight = _demo_analyze_restaurant(rest_row, rest_reviews)
                row_model_label = "demo-heuristic-v1"
            except (ValueError, KeyError, TypeError) as exc:
                logger.warning(
                    "Malformed LLM response for %s (%s); using local NLP fallback for this row.",
                    rid,
                    exc,
                )
                insight = _demo_analyze_restaurant(rest_row, rest_reviews)
                row_model_label = "demo-heuristic-v1"
        else:
            insight = _demo_analyze_restaurant(rest_row, rest_reviews)
            row_model_label = "demo-heuristic-v1"

        records.append(
            {
                "restaurant_id": rid,
                "restaurant_name": str(rest_row["name"]),
                "city": str(rest_row["city"]),
                "sentiment": insight["sentiment"],
                "sentiment_score": insight["sentiment_score"],
                "key_themes": json.dumps(insight["key_themes"]),
                "summary": insight["summary"],
                "price_perception": insight["price_perception"],
                "service_quality": insight["service_quality"],
                "model_used": row_model_label,
                "updated_at": now_iso,
            }
        )

        if idx % batch_size == 0 or idx == total:
            logger.info("Enriched %d / %d restaurants", idx, total)

    insights_df = pd.DataFrame(records)
    _save_insights_to_local(insights_df, cfg)

    if cfg.has_snowflake_credentials and cfg.demo_mode_flag not in {"1", "true", "yes"}:
        _save_insights_to_snowflake(insights_df, cfg)

    return insights_df


def main() -> None:
    parser = argparse.ArgumentParser(description="Enrich Zomato restaurants using GPT-4o-mini.")
    parser.add_argument("--limit", type=int, default=None, help="Max restaurants to enrich (default: all)")
    parser.add_argument("--batch-size", type=int, default=50, help="Progress logging batch size")
    args = parser.parse_args()
    df = run_llm_enrichment(limit=args.limit, batch_size=args.batch_size)
    print(f"Enriched {len(df)} restaurants.")
    print(df[["restaurant_id", "restaurant_name", "sentiment", "sentiment_score", "price_perception"]].head(5))


if __name__ == "__main__":
    main()
