"""Snowflake connection & local Demo Mode SQLite warehouse adapter.

Provides a unified interface (`run_query`, `execute_statement`, `fetch_table`)
that connects to Snowflake when credentials are present and transparently
falls back to a local SQLite Medallion/Gold mirror built from `data/raw/`
when running in DEMO MODE.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import pandas as pd

from src.utils.config import Settings, get_settings

logger = logging.getLogger(__name__)

_CITY_CANONICAL_MAP = {
    "bengaluru": "Bangalore",
    "bangalore": "Bangalore",
    "new delhi": "Delhi",
    "delhi": "Delhi",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "hyderabad": "Hyderabad",
    "pune": "Pune",
    "chennai": "Chennai",
    "kolkata": "Kolkata",
    "jaipur": "Jaipur",
}


def _standardize_city(value: Any) -> str:
    if pd.isna(value):
        return "Unknown"
    cleaned = str(value).strip()
    return _CITY_CANONICAL_MAP.get(cleaned.lower(), cleaned.title())


def _clean_bool(value: Any) -> bool:
    return str(value).strip().lower() in {"yes", "true", "1", "y"}


def _demo_db_path(settings: Settings) -> Path:
    return settings.demo_data_dir / "zomato_demo_gold.db"


def ensure_demo_warehouse(settings: Settings | None = None, force_rebuild: bool = False) -> Path:
    """Build or return a local SQLite database mirroring Snowflake GOLD tables."""
    cfg = settings or get_settings()
    db_path = _demo_db_path(cfg)
    raw_rest = cfg.raw_data_dir / "restaurants.csv"
    raw_rev = cfg.raw_data_dir / "reviews.csv"

    if not raw_rest.exists() or not raw_rev.exists():
        from scripts.generate_sample_data import generate_dataset

        generate_dataset(output_dir=cfg.raw_data_dir)

    if db_path.exists() and not force_rebuild:
        raw_mtime = max(raw_rest.stat().st_mtime, raw_rev.stat().st_mtime)
        if db_path.stat().st_mtime >= raw_mtime:
            return db_path

    logger.info("Building local Demo Mode Gold warehouse at %s", db_path)
    df_rest = pd.read_csv(raw_rest)
    df_rev = pd.read_csv(raw_rev)

    # Mirror stg_restaurants cleaning
    df_rest["name"] = df_rest["name"].astype(str).str.strip()
    df_rest["city"] = df_rest["city"].apply(_standardize_city)
    df_rest["locality"] = df_rest["locality"].fillna("Unknown").astype(str).str.strip()
    df_rest["cuisines"] = df_rest["cuisines"].fillna("Multi-Cuisine").astype(str).str.strip()
    df_rest["primary_cuisine"] = df_rest["cuisines"].apply(
        lambda x: x.split(",")[0].strip() if x else "Multi-Cuisine"
    )
    df_rest["avg_cost_for_two"] = pd.to_numeric(df_rest["avg_cost_for_two"], errors="coerce").fillna(500).astype(int)
    df_rest["rating"] = pd.to_numeric(df_rest["rating"], errors="coerce")
    df_rest["votes"] = pd.to_numeric(df_rest["votes"], errors="coerce").fillna(0).astype(int)
    df_rest["price_range"] = pd.to_numeric(df_rest["price_range"], errors="coerce").fillna(2).astype(int)
    df_rest["has_online_delivery"] = df_rest["has_online_delivery"].apply(_clean_bool).astype(int)
    df_rest["has_table_booking"] = df_rest["has_table_booking"].apply(_clean_bool).astype(int)

    # Mirror stg_reviews cleaning
    df_rev["user_name"] = df_rev["user_name"].fillna("Anonymous").astype(str).str.strip()
    df_rev["review_text"] = (
        df_rev["review_text"]
        .fillna("")
        .astype(str)
        .str.replace(r"\s+", " ", regex=True)
        .str.strip()
    )
    df_rev["rating"] = pd.to_numeric(df_rev["rating"], errors="coerce")
    df_rev = df_rev[df_rev["rating"].between(1, 5)].copy()
    df_rev["rating"] = df_rev["rating"].astype(int)
    df_rev["review_date"] = pd.to_datetime(df_rev["review_date"], errors="coerce").dt.strftime("%Y-%m-%d")
    df_rev = df_rev.dropna(subset=["review_id", "restaurant_id", "review_date"])
    df_rev["review_length"] = df_rev["review_text"].str.len()
    df_rev["sentiment_label"] = df_rev["sentiment_hint"].fillna("mixed").astype(str).str.lower()

    # Mirror int_restaurant_enriched
    rev_agg = (
        df_rev.groupby("restaurant_id")
        .agg(
            avg_review_rating=("rating", "mean"),
            review_count=("review_id", "count"),
            avg_review_length=("review_length", "mean"),
            positive_review_count=("rating", lambda s: int((s >= 4).sum())),
            negative_review_count=("rating", lambda s: int((s <= 2).sum())),
            latest_review_date=("review_date", "max"),
        )
        .reset_index()
    )
    rev_agg["avg_review_rating"] = rev_agg["avg_review_rating"].round(2)
    rev_agg["avg_review_length"] = rev_agg["avg_review_length"].round(1)

    dim_restaurants = df_rest.merge(rev_agg, on="restaurant_id", how="left")
    dim_restaurants["review_count"] = dim_restaurants["review_count"].fillna(0).astype(int)
    dim_restaurants["positive_review_count"] = dim_restaurants["positive_review_count"].fillna(0).astype(int)
    dim_restaurants["negative_review_count"] = dim_restaurants["negative_review_count"].fillna(0).astype(int)
    dim_restaurants["rating_tier"] = pd.cut(
        dim_restaurants["rating"].fillna(0),
        bins=[-1, 2.99, 3.69, 4.19, 5.0],
        labels=["Needs Improvement", "Average", "Good", "Excellent"],
    ).astype(str)
    dim_restaurants["cost_bucket"] = pd.cut(
        dim_restaurants["avg_cost_for_two"],
        bins=[0, 499, 1099, 1999, 100000],
        labels=["Budget", "Moderate", "Upscale", "Fine Dining"],
    ).astype(str)

    # Mirror fct_reviews
    fct_reviews = df_rev.merge(
        dim_restaurants[["restaurant_id", "name", "city", "primary_cuisine", "price_range"]],
        on="restaurant_id",
        how="inner",
    ).rename(columns={"name": "restaurant_name"})

    # Mirror mart_top_cuisines (explode cuisines)
    exploded = dim_restaurants.assign(
        cuisine=dim_restaurants["cuisines"].str.split(",")
    ).explode("cuisine")
    exploded["cuisine"] = exploded["cuisine"].str.strip()
    mart_top_cuisines = (
        exploded[exploded["cuisine"] != ""]
        .groupby("cuisine", as_index=False)
        .agg(
            restaurant_count=("restaurant_id", "count"),
            avg_rating=("rating", "mean"),
            avg_cost_for_two=("avg_cost_for_two", "mean"),
            total_votes=("votes", "sum"),
            total_reviews=("review_count", "sum"),
        )
    )
    mart_top_cuisines["avg_rating"] = mart_top_cuisines["avg_rating"].round(2)
    mart_top_cuisines["avg_cost_for_two"] = mart_top_cuisines["avg_cost_for_two"].round(0)
    mart_top_cuisines = (
        mart_top_cuisines.sort_values(
            ["avg_rating", "restaurant_count"], ascending=[False, False]
        )
        .head(20)
        .reset_index(drop=True)
    )

    # Mirror mart_city_performance
    mart_city_performance = (
        dim_restaurants.groupby("city", as_index=False)
        .agg(
            restaurant_count=("restaurant_id", "count"),
            avg_cost_for_two=("avg_cost_for_two", "mean"),
            avg_rating=("rating", "mean"),
            total_votes=("votes", "sum"),
            total_reviews=("review_count", "sum"),
            online_delivery_pct=("has_online_delivery", lambda s: round(float(s.mean()) * 100, 1)),
            table_booking_pct=("has_table_booking", lambda s: round(float(s.mean()) * 100, 1)),
        )
        .sort_values("restaurant_count", ascending=False)
        .reset_index(drop=True)
    )
    mart_city_performance["avg_cost_for_two"] = mart_city_performance["avg_cost_for_two"].round(0)
    mart_city_performance["avg_rating"] = mart_city_performance["avg_rating"].round(2)

    with sqlite3.connect(db_path) as conn:
        dim_restaurants.to_sql("DIM_RESTAURANTS", conn, if_exists="replace", index=False)
        fct_reviews.to_sql("FCT_REVIEWS", conn, if_exists="replace", index=False)
        mart_top_cuisines.to_sql("MART_TOP_CUISINES", conn, if_exists="replace", index=False)
        mart_city_performance.to_sql("MART_CITY_PERFORMANCE", conn, if_exists="replace", index=False)

        ai_csv = cfg.demo_data_dir / "restaurant_ai_insights.csv"
        if ai_csv.exists():
            ai_df = pd.read_csv(ai_csv).drop_duplicates(subset=["restaurant_id"], keep="last")
            ai_df.to_sql("RESTAURANT_AI_INSIGHTS", conn, if_exists="replace", index=False)
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_ai_restaurant_id ON RESTAURANT_AI_INSIGHTS (restaurant_id)"
            )
        else:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS RESTAURANT_AI_INSIGHTS (
                    restaurant_id TEXT PRIMARY KEY,
                    restaurant_name TEXT,
                    city TEXT,
                    sentiment TEXT,
                    sentiment_score REAL,
                    key_themes TEXT,
                    summary TEXT,
                    price_perception TEXT,
                    service_quality TEXT,
                    model_used TEXT,
                    updated_at TEXT
                )
                """
            )
        conn.commit()

    return db_path


def _adapt_snowflake_sql_to_sqlite(sql: str) -> str:
    """Translate common Snowflake qualifiers/syntax to local SQLite Gold table names."""
    adapted = sql.strip()
    adapted = re.sub(
        r"\b(?:ZOMATO_DB\.)?(?:GOLD|SILVER|BRONZE)\.",
        "",
        adapted,
        flags=re.IGNORECASE,
    )
    adapted = re.sub(r"\bILIKE\b", "LIKE", adapted, flags=re.IGNORECASE)
    return adapted


@contextmanager
def get_snowflake_connection(settings: Settings | None = None) -> Iterator[Any]:
    """Yield an active Snowflake connection using environment credentials."""
    cfg = settings or get_settings()
    if not cfg.has_snowflake_credentials:
        raise RuntimeError(
            "Snowflake credentials are not configured. Set SNOWFLAKE_ACCOUNT, "
            "SNOWFLAKE_USER, and SNOWFLAKE_PASSWORD in .env."
        )
    import snowflake.connector

    conn = snowflake.connector.connect(
        account=cfg.snowflake_account,
        user=cfg.snowflake_user,
        password=cfg.snowflake_password,
        warehouse=cfg.snowflake_warehouse,
        database=cfg.snowflake_database,
        schema=cfg.snowflake_schema,
        role=cfg.snowflake_role,
    )
    try:
        yield conn
    finally:
        conn.close()


def run_query(
    sql: str,
    params: dict[str, Any] | tuple[Any, ...] | None = None,
    settings: Settings | None = None,
    force_demo: bool = False,
) -> pd.DataFrame:
    """Execute a SELECT query against Snowflake or the local Demo Mode SQLite DB."""
    cfg = settings or get_settings()
    if force_demo or not cfg.has_snowflake_credentials or cfg.demo_mode_flag in {"1", "true", "yes"}:
        db_path = ensure_demo_warehouse(cfg)
        sqlite_sql = _adapt_snowflake_sql_to_sqlite(sql)
        with sqlite3.connect(db_path) as conn:
            return pd.read_sql_query(sqlite_sql, conn, params=params)

    with get_snowflake_connection(cfg) as conn:
        cur = conn.cursor()
        try:
            cur.execute(sql, params) if params else cur.execute(sql)
            columns = [desc[0].lower() for desc in cur.description] if cur.description else []
            rows = cur.fetchall()
            return pd.DataFrame(rows, columns=columns)
        finally:
            cur.close()


def execute_statement(
    sql: str,
    params: tuple[Any, ...] | dict[str, Any] | None = None,
    settings: Settings | None = None,
) -> int:
    """Execute a DDL/DML statement on Snowflake (or local SQLite in Demo Mode)."""
    cfg = settings or get_settings()
    if not cfg.has_snowflake_credentials or cfg.demo_mode_flag in {"1", "true", "yes"}:
        db_path = ensure_demo_warehouse(cfg)
        sqlite_sql = _adapt_snowflake_sql_to_sqlite(sql)
        with sqlite3.connect(db_path) as conn:
            cur = conn.cursor()
            cur.execute(sqlite_sql, params or ())
            conn.commit()
            return cur.rowcount

    with get_snowflake_connection(cfg) as conn:
        cur = conn.cursor()
        try:
            cur.execute(sql, params) if params else cur.execute(sql)
            conn.commit()
            return cur.rowcount if cur.rowcount is not None else 0
        finally:
            cur.close()


def fetch_gold_table(table_name: str, settings: Settings | None = None) -> pd.DataFrame:
    """Fetch an entire GOLD layer table safely."""
    allowed_tables = {
        "DIM_RESTAURANTS",
        "FCT_REVIEWS",
        "MART_TOP_CUISINES",
        "MART_CITY_PERFORMANCE",
        "RESTAURANT_AI_INSIGHTS",
    }
    normalized = table_name.strip().upper()
    if normalized not in allowed_tables:
        raise ValueError(f"Unsupported GOLD table: {table_name}")
    cfg = settings or get_settings()
    sql = f"SELECT * FROM {cfg.snowflake_database}.GOLD.{normalized}"
    df = run_query(sql, settings=cfg)
    df.columns = [c.lower() for c in df.columns]
    return df


def fetch_all_gold_tables(settings: Settings | None = None) -> dict[str, pd.DataFrame]:
    """Fetch all 5 GOLD tables using a single Snowflake session (or local Demo DB)."""
    cfg = settings or get_settings()
    table_map = {
        "dim_restaurants": "DIM_RESTAURANTS",
        "fct_reviews": "FCT_REVIEWS",
        "mart_top_cuisines": "MART_TOP_CUISINES",
        "mart_city_performance": "MART_CITY_PERFORMANCE",
        "ai_insights": "RESTAURANT_AI_INSIGHTS",
    }

    if not cfg.has_snowflake_credentials or cfg.demo_mode_flag in {"1", "true", "yes"}:
        db_path = ensure_demo_warehouse(cfg)
        result: dict[str, pd.DataFrame] = {}
        with sqlite3.connect(db_path) as conn:
            for key, tbl in table_map.items():
                df = pd.read_sql_query(f"SELECT * FROM {tbl}", conn)
                df.columns = [c.lower() for c in df.columns]
                result[key] = df
        return result

    result = {}
    with get_snowflake_connection(cfg) as conn:
        cur = conn.cursor()
        try:
            for key, tbl in table_map.items():
                cur.execute(f"SELECT * FROM {cfg.snowflake_database}.GOLD.{tbl}")
                try:
                    df = cur.fetch_pandas_all()
                except Exception:
                    cols = [d[0].lower() for d in cur.description] if cur.description else []
                    df = pd.DataFrame(cur.fetchall(), columns=cols)
                df.columns = [c.lower() for c in df.columns]
                result[key] = df
        finally:
            cur.close()
    return result
