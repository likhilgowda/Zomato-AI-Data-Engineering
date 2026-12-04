"""Load partitioned raw CSV files from S3 stage into Snowflake BRONZE tables.

Executes Snowflake `COPY INTO` for:
- `ZOMATO_DB.BRONZE.RESTAURANTS_RAW`
- `ZOMATO_DB.BRONZE.REVIEWS_RAW`

Logs rows parsed, rows loaded, and errors seen. Falls back cleanly to
building/verifying the local Demo Mode warehouse when Snowflake credentials
are not configured.
"""

from __future__ import annotations

import argparse
import logging
from datetime import datetime, timezone
from typing import Any

import pandas as pd

from src.utils.config import Settings, get_settings
from src.utils.snowflake_conn import ensure_demo_warehouse, get_snowflake_connection

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


def _partition_subpath(run_date: str | None) -> str:
    dt = (
        datetime.strptime(run_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        if run_date
        else datetime.now(timezone.utc)
    )
    return f"{dt:%Y/%m/%d}"


def load_s3_to_bronze(
    run_date: str | None = None,
    truncate_before_load: bool = True,
    settings: Settings | None = None,
) -> dict[str, dict[str, Any]]:
    """Copy partitioned S3 CSV files into Snowflake BRONZE tables."""
    cfg = settings or get_settings()
    partition = _partition_subpath(run_date)

    if not cfg.has_snowflake_credentials or cfg.demo_mode_flag in {"1", "true", "yes"}:
        logger.warning(
            "Snowflake credentials not configured (DEMO MODE). Refreshing local warehouse."
        )
        db_path = ensure_demo_warehouse(cfg, force_rebuild=True)
        rest_rows = len(pd.read_csv(cfg.raw_data_dir / "restaurants.csv"))
        rev_rows = len(pd.read_csv(cfg.raw_data_dir / "reviews.csv"))
        summary = {
            "RESTAURANTS_RAW": {"status": "DEMO_LOADED", "rows_loaded": rest_rows, "errors_seen": 0},
            "REVIEWS_RAW": {"status": "DEMO_LOADED", "rows_loaded": rev_rows, "errors_seen": 0},
            "demo_db": {"path": str(db_path)},
        }
        logger.info("[DEMO BRONZE] Loaded RESTAURANTS_RAW=%d, REVIEWS_RAW=%d", rest_rows, rev_rows)
        return summary

    targets = [
        {
            "table": f"{cfg.snowflake_database}.BRONZE.RESTAURANTS_RAW",
            "stage_path": f"@{cfg.snowflake_database}.BRONZE.ZOMATO_S3_STAGE/raw/restaurants/{partition}/",
            "columns": (
                "restaurant_id, name, city, locality, cuisines, avg_cost_for_two, "
                "rating, votes, price_range, has_online_delivery, has_table_booking, "
                "latitude, longitude"
            ),
        },
        {
            "table": f"{cfg.snowflake_database}.BRONZE.REVIEWS_RAW",
            "stage_path": f"@{cfg.snowflake_database}.BRONZE.ZOMATO_S3_STAGE/raw/reviews/{partition}/",
            "columns": (
                "review_id, restaurant_id, user_name, review_text, "
                "rating, review_date, sentiment_hint"
            ),
        },
    ]

    results: dict[str, dict[str, Any]] = {}
    with get_snowflake_connection(cfg) as conn:
        cur = conn.cursor()
        try:
            for item in targets:
                table = item["table"]
                if truncate_before_load:
                    logger.info("Truncating %s before daily load", table)
                    cur.execute(f"TRUNCATE TABLE IF EXISTS {table}")

                copy_sql = f"""
                    COPY INTO {table} ({item['columns']})
                    FROM {item['stage_path']}
                    FILE_FORMAT = (FORMAT_NAME = '{cfg.snowflake_database}.BRONZE.ZOMATO_CSV_FORMAT')
                    PATTERN = '.*\\.csv'
                    ON_ERROR = 'CONTINUE'
                    FORCE = TRUE
                """
                logger.info("Running COPY INTO for %s from %s", table, item["stage_path"])
                cur.execute(copy_sql)
                copy_rows = cur.fetchall()
                col_names = [d[0].lower() for d in cur.description] if cur.description else []

                rows_loaded = 0
                errors_seen = 0
                status = "NO_FILES"
                for row in copy_rows:
                    row_dict = dict(zip(col_names, row))
                    status = str(row_dict.get("status", "UNKNOWN"))
                    rows_loaded += int(row_dict.get("rows_loaded") or 0)
                    errors_seen += int(row_dict.get("errors_seen") or 0)

                cur.execute(f"SELECT COUNT(*) FROM {table}")
                total_table_rows = int(cur.fetchone()[0])

                short_name = table.split(".")[-1]
                results[short_name] = {
                    "status": status,
                    "rows_loaded": rows_loaded,
                    "errors_seen": errors_seen,
                    "total_table_rows": total_table_rows,
                }
                logger.info(
                    "BRONZE load %s -> status=%s, rows_loaded=%d, errors_seen=%d, total_rows=%d",
                    short_name, status, rows_loaded, errors_seen, total_table_rows,
                )
                if errors_seen > 0:
                    logger.warning("%d errors encountered while loading %s", errors_seen, short_name)

            conn.commit()
        finally:
            cur.close()

    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Load S3 CSVs into Snowflake BRONZE tables.")
    parser.add_argument("--date", type=str, default=None, help="Partition date YYYY-MM-DD (UTC)")
    parser.add_argument("--append", action="store_true", help="Append instead of truncating BRONZE tables")
    args = parser.parse_args()
    res = load_s3_to_bronze(run_date=args.date, truncate_before_load=not args.append)
    print(res)


if __name__ == "__main__":
    main()
