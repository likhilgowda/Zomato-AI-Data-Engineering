"""Initialize Snowflake Warehouse, Database, Medallion Schemas, Stage, and Tables.

Reads `snowflake/setup.sql`, injects `S3_BUCKET`, `AWS_ACCESS_KEY_ID`, and
`AWS_SECRET_ACCESS_KEY` from `.env`, and executes each statement via
`snowflake-connector-python`.

Run once after setting SNOWFLAKE_ACCOUNT, SNOWFLAKE_USER, and SNOWFLAKE_PASSWORD in `.env`:
    python scripts/init_snowflake.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import snowflake.connector
import sqlparse

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.utils.config import get_settings


def main() -> None:
    cfg = get_settings()
    if not cfg.has_snowflake_credentials:
        raise SystemExit(
            "Snowflake credentials are not configured in .env. "
            "Please set SNOWFLAKE_ACCOUNT, SNOWFLAKE_USER, and SNOWFLAKE_PASSWORD first."
        )

    setup_sql_path = cfg.project_root / "snowflake" / "setup.sql"
    sql_text = setup_sql_path.read_text(encoding="utf-8")
    sql_text = sql_text.replace("s3://zomato-ai-data-lake-755329540298/", f"s3://{cfg.s3_bucket}/")
    sql_text = sql_text.replace("<AWS_ACCESS_KEY_ID>", cfg.aws_access_key_id)
    sql_text = sql_text.replace("<AWS_SECRET_ACCESS_KEY>", cfg.aws_secret_access_key)

    cleaned_statements: list[str] = []
    for chunk in sqlparse.split(sql_text):
        non_comment_lines = [
            line for line in chunk.splitlines() if not line.strip().startswith("--")
        ]
        stmt = "\n".join(non_comment_lines).strip()
        if stmt:
            cleaned_statements.append(stmt)

    conn = snowflake.connector.connect(
        account=cfg.snowflake_account,
        user=cfg.snowflake_user,
        password=cfg.snowflake_password,
        role=cfg.snowflake_role,
    )
    try:
        cur = conn.cursor()
        try:
            for idx, stmt in enumerate(cleaned_statements, start=1):
                first_line = stmt.splitlines()[0][:70]
                print(f"[{idx}/{len(cleaned_statements)}] Executing: {first_line}")
                cur.execute(stmt)
            conn.commit()
        finally:
            cur.close()
    finally:
        conn.close()

    print("Snowflake setup completed successfully!")


if __name__ == "__main__":
    main()
