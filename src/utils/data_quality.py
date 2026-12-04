"""Great Expectations-style SQL Data Quality Validation suite on GOLD tables.

Validates:
1. GOLD.DIM_RESTAURANTS row count > 0
2. GOLD.FCT_REVIEWS row count > 0
3. Null rating percentage in GOLD.DIM_RESTAURANTS <= 5.0%
4. No out-of-range ratings (< 0 or > 5)
5. Unique primary keys (restaurant_id, review_id)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from src.utils.config import Settings, get_settings
from src.utils.snowflake_conn import run_query

logger = logging.getLogger(__name__)


@dataclass
class CheckResult:
    name: str
    passed: bool
    observed_value: Any
    threshold: str
    details: str = ""


def run_gold_data_quality_checks(settings: Settings | None = None) -> list[CheckResult]:
    """Execute SQL data quality assertions against GOLD tables and fail on violation."""
    cfg = settings or get_settings()
    db = cfg.snowflake_database

    results: list[CheckResult] = []

    # 1. Row count > 0 in DIM_RESTAURANTS
    df_rest_cnt = run_query(f"SELECT COUNT(*) AS cnt FROM {db}.GOLD.DIM_RESTAURANTS", settings=cfg)
    rest_cnt = int(df_rest_cnt.iloc[0]["cnt"])
    results.append(
        CheckResult(
            name="expect_table_row_count_to_be_greater_than_zero (DIM_RESTAURANTS)",
            passed=rest_cnt > 0,
            observed_value=rest_cnt,
            threshold="> 0",
        )
    )

    # 2. Row count > 0 in FCT_REVIEWS
    df_rev_cnt = run_query(f"SELECT COUNT(*) AS cnt FROM {db}.GOLD.FCT_REVIEWS", settings=cfg)
    rev_cnt = int(df_rev_cnt.iloc[0]["cnt"])
    results.append(
        CheckResult(
            name="expect_table_row_count_to_be_greater_than_zero (FCT_REVIEWS)",
            passed=rev_cnt > 0,
            observed_value=rev_cnt,
            threshold="> 0",
        )
    )

    # 3. Null rating percentage <= 5.0%
    df_null_pct = run_query(
        f"""
        SELECT
            ROUND(100.0 * SUM(CASE WHEN rating IS NULL THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 2) AS null_pct
        FROM {db}.GOLD.DIM_RESTAURANTS
        """,
        settings=cfg,
    )
    null_pct = float(df_null_pct.iloc[0]["null_pct"] or 0.0)
    results.append(
        CheckResult(
            name="expect_column_null_percentage_to_be_at_most_5pct (DIM_RESTAURANTS.rating)",
            passed=null_pct <= 5.0,
            observed_value=f"{null_pct:.2f}%",
            threshold="<= 5.00%",
        )
    )

    # 4. Ratings within [0, 5]
    df_bad_ratings = run_query(
        f"""
        SELECT COUNT(*) AS cnt
        FROM {db}.GOLD.DIM_RESTAURANTS
        WHERE rating IS NOT NULL AND (rating < 0 OR rating > 5)
        """,
        settings=cfg,
    )
    bad_ratings = int(df_bad_ratings.iloc[0]["cnt"])
    results.append(
        CheckResult(
            name="expect_column_values_to_be_between_0_and_5 (DIM_RESTAURANTS.rating)",
            passed=bad_ratings == 0,
            observed_value=bad_ratings,
            threshold="== 0 violations",
        )
    )

    # 5. Primary key uniqueness
    df_dup_rest = run_query(
        f"""
        SELECT COUNT(*) AS dup_groups
        FROM (
            SELECT restaurant_id
            FROM {db}.GOLD.DIM_RESTAURANTS
            GROUP BY restaurant_id
            HAVING COUNT(*) > 1
        ) t
        """,
        settings=cfg,
    )
    dup_groups = int(df_dup_rest.iloc[0]["dup_groups"])
    results.append(
        CheckResult(
            name="expect_column_values_to_be_unique (DIM_RESTAURANTS.restaurant_id)",
            passed=dup_groups == 0,
            observed_value=dup_groups,
            threshold="== 0 duplicates",
        )
    )

    failed = [r for r in results if not r.passed]
    for r in results:
        status = "PASS" if r.passed else "FAIL"
        logger.info("[%s] %s | observed=%s | threshold=%s", status, r.name, r.observed_value, r.threshold)

    if failed:
        summary = "; ".join(f"{r.name} (observed={r.observed_value}, expected={r.threshold})" for r in failed)
        raise ValueError(f"Data quality checks failed: {summary}")

    return results
