"""Apache Airflow 2.8 Daily Medallion + AI Pipeline for Zomato Data Engineering.

Pipeline order:
    extract_to_s3 >> load_bronze >> dbt_run >> llm_enrichment >> data_quality_checks
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from airflow import DAG
from airflow.operators.python import PythonOperator

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.generate_sample_data import generate_dataset
from src.ai.llm_enrichment import run_llm_enrichment
from src.ai.rag_engine import index_reviews
from src.ingestion.load_s3_to_snowflake import load_s3_to_bronze
from src.ingestion.upload_to_s3 import upload_raw_files_to_s3
from src.utils.config import get_settings
from src.utils.data_quality import run_gold_data_quality_checks
from src.utils.snowflake_conn import ensure_demo_warehouse

logger = logging.getLogger(__name__)


def task_extract_to_s3(**context) -> dict[str, str]:
    """Ensure raw CSVs exist and upload to AWS S3 with YYYY/MM/DD partitioning."""
    cfg = get_settings()
    rest_csv = cfg.raw_data_dir / "restaurants.csv"
    rev_csv = cfg.raw_data_dir / "reviews.csv"
    if not rest_csv.exists() or not rev_csv.exists():
        logger.info("Raw CSVs missing; generating synthetic dataset...")
        generate_dataset(output_dir=cfg.raw_data_dir)

    run_date = context.get("ds")
    uris = upload_raw_files_to_s3(run_date=run_date, settings=cfg)
    logger.info("S3 extraction complete: %s", uris)
    return uris


def task_load_bronze(**context) -> dict:
    """Load partitioned S3 files into Snowflake BRONZE tables."""
    cfg = get_settings()
    run_date = context.get("ds")
    summary = load_s3_to_bronze(run_date=run_date, settings=cfg)
    logger.info("BRONZE load complete: %s", summary)
    return summary


def task_dbt_run(**context) -> str:
    """Execute `dbt build` against Snowflake (or rebuild local Demo Medallion warehouse)."""
    cfg = get_settings()
    if not cfg.has_snowflake_credentials or cfg.demo_mode_flag in {"1", "true", "yes"}:
        logger.warning("Snowflake credentials absent (DEMO MODE); rebuilding local Gold warehouse.")
        db_path = ensure_demo_warehouse(cfg, force_rebuild=True)
        return f"DEMO_DB_REBUILT:{db_path}"

    dbt_dir = cfg.project_root / "dbt_zomato"
    cmd = [
        "dbt",
        "build",
        "--no-partial-parse",
        "--project-dir",
        str(dbt_dir),
        "--profiles-dir",
        str(dbt_dir),
    ]
    logger.info("Running dbt command: %s", " ".join(cmd))
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    logger.info("dbt stdout:\n%s", proc.stdout)
    if proc.returncode != 0:
        logger.error("dbt stderr:\n%s", proc.stderr)
        raise RuntimeError(f"dbt build failed with exit code {proc.returncode}")
    return "DBT_BUILD_SUCCEEDED"


def task_llm_enrichment(**context) -> int:
    """Run LLM review enrichment into GOLD.RESTAURANT_AI_INSIGHTS and refresh RAG index."""
    cfg = get_settings()
    limit_env = os.getenv("LLM_ENRICH_LIMIT", "").strip()
    if limit_env.isdigit() and int(limit_env) > 0:
        limit: int | None = int(limit_env)
    else:
        limit = None if cfg.active_llm_provider == "demo" else 20

    insights_df = run_llm_enrichment(limit=limit, settings=cfg)
    rag_count = index_reviews(max_reviews=5000, settings=cfg)
    logger.info(
        "AI layer finished: enriched=%d restaurants, indexed=%d reviews in ChromaDB",
        len(insights_df),
        rag_count,
    )
    return len(insights_df)


def task_data_quality_checks(**context) -> list[dict]:
    """Fail pipeline if GOLD row counts == 0 or null rating percentage > 5%."""
    cfg = get_settings()
    checks = run_gold_data_quality_checks(settings=cfg)
    return [
        {
            "name": c.name,
            "passed": c.passed,
            "observed": c.observed_value,
            "threshold": c.threshold,
        }
        for c in checks
    ]


default_args = {
    "owner": "data-engineering",
    "depends_on_past": False,
    "retries": 1,
    "retry_delay": timedelta(minutes=5),
}

with DAG(
    dag_id="zomato_daily_pipeline",
    description="End-to-end Zomato Medallion + AI enrichment daily pipeline",
    default_args=default_args,
    start_date=datetime(2026, 1, 1),
    schedule="@daily",
    catchup=False,
    tags=["zomato", "medallion", "snowflake", "dbt", "ai"],
) as dag:
    extract_to_s3 = PythonOperator(
        task_id="extract_to_s3",
        python_callable=task_extract_to_s3,
    )

    load_bronze = PythonOperator(
        task_id="load_bronze",
        python_callable=task_load_bronze,
    )

    dbt_run = PythonOperator(
        task_id="dbt_run",
        python_callable=task_dbt_run,
    )

    llm_enrichment = PythonOperator(
        task_id="llm_enrichment",
        python_callable=task_llm_enrichment,
    )

    data_quality_checks = PythonOperator(
        task_id="data_quality_checks",
        python_callable=task_data_quality_checks,
    )

    extract_to_s3 >> load_bronze >> dbt_run >> llm_enrichment >> data_quality_checks
