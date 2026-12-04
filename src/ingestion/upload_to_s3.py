"""Upload raw Zomato CSV files to AWS S3 with YYYY/MM/DD date partitioning.

Uploads:
- `data/raw/restaurants.csv` -> `s3://{bucket}/raw/restaurants/YYYY/MM/DD/restaurants.csv`
- `data/raw/reviews.csv`     -> `s3://{bucket}/raw/reviews/YYYY/MM/DD/reviews.csv`

When AWS credentials are missing (DEMO MODE), writes a partitioned local staging
copy under `data/demo/s3_mirror/` and returns the simulated S3 URIs so the
pipeline remains runnable end-to-end.
"""

from __future__ import annotations

import argparse
import logging
import shutil
from datetime import datetime, timezone
from pathlib import Path

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from src.utils.config import Settings, get_settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


def build_s3_key(dataset_name: str, filename: str, run_date: str | None = None) -> str:
    """Return partitioned S3 key `raw/<dataset>/YYYY/MM/DD/<filename>`."""
    dt = (
        datetime.strptime(run_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        if run_date
        else datetime.now(timezone.utc)
    )
    return f"raw/{dataset_name}/{dt:%Y/%m/%d}/{filename}"


def upload_raw_files_to_s3(
    run_date: str | None = None,
    settings: Settings | None = None,
    dry_run: bool = False,
) -> dict[str, str]:
    """Upload raw CSV files to AWS S3 (or local S3 mirror in DEMO MODE)."""
    cfg = settings or get_settings()
    datasets = {
        "restaurants": cfg.raw_data_dir / "restaurants.csv",
        "reviews": cfg.raw_data_dir / "reviews.csv",
    }

    for name, path in datasets.items():
        if not path.exists():
            raise FileNotFoundError(
                f"Raw file for '{name}' not found at {path}. "
                "Run `python scripts/generate_sample_data.py` first."
            )

    uploaded_uris: dict[str, str] = {}

    if not cfg.has_aws_credentials or cfg.demo_mode_flag in {"1", "true", "yes"}:
        logger.warning(
            "AWS credentials not configured (DEMO MODE). Staging partitioned files locally."
        )
        for dataset_name, local_path in datasets.items():
            s3_key = build_s3_key(dataset_name, local_path.name, run_date=run_date)
            mirror_path = cfg.demo_data_dir / "s3_mirror" / s3_key
            if not dry_run:
                mirror_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(local_path, mirror_path)
            uri = f"s3://{cfg.s3_bucket}/{s3_key}"
            uploaded_uris[dataset_name] = uri
            logger.info("[DEMO S3] Staged %s -> %s (local: %s)", local_path.name, uri, mirror_path)
        return uploaded_uris

    s3_client = boto3.client(
        "s3",
        aws_access_key_id=cfg.aws_access_key_id,
        aws_secret_access_key=cfg.aws_secret_access_key,
        region_name=cfg.aws_region,
    )

    for dataset_name, local_path in datasets.items():
        s3_key = build_s3_key(dataset_name, local_path.name, run_date=run_date)
        uri = f"s3://{cfg.s3_bucket}/{s3_key}"
        if dry_run:
            logger.info("[DRY RUN] Would upload %s -> %s", local_path, uri)
            uploaded_uris[dataset_name] = uri
            continue

        try:
            file_size_mb = local_path.stat().st_size / (1024 * 1024)
            logger.info("Uploading %s (%.2f MB) -> %s", local_path.name, file_size_mb, uri)
            s3_client.upload_file(
                Filename=str(local_path),
                Bucket=cfg.s3_bucket,
                Key=s3_key,
                ExtraArgs={"ContentType": "text/csv"},
            )
            uploaded_uris[dataset_name] = uri
            logger.info("Successfully uploaded %s", uri)
        except (BotoCoreError, ClientError) as exc:
            logger.error("Failed uploading %s to S3: %s", local_path, exc)
            raise

    return uploaded_uris


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload raw Zomato CSVs to S3.")
    parser.add_argument("--date", type=str, default=None, help="Partition date YYYY-MM-DD (UTC)")
    parser.add_argument("--dry-run", action="store_true", help="Print target S3 paths without uploading")
    args = parser.parse_args()
    uris = upload_raw_files_to_s3(run_date=args.date, dry_run=args.dry_run)
    for k, v in uris.items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    main()
