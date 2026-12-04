"""Centralized configuration loader for Zomato AI Data Engineering.

Loads environment variables safely from `.env` using python-dotenv and provides
mode-detection helpers so each layer (AWS S3, Snowflake, OpenAI / Groq LLM)
automatically uses live services when configured or falls back to Demo Mode.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_PATH = PROJECT_ROOT / ".env"
if ENV_PATH.exists():
    load_dotenv(dotenv_path=ENV_PATH, override=True)
else:
    load_dotenv(override=False)


def _sync_streamlit_secrets() -> None:
    """Copy top-level Streamlit Community Cloud secrets into os.environ when present."""
    try:
        import streamlit as st
        from streamlit.errors import StreamlitSecretNotFoundError

        try:
            secrets = st.secrets
            for key in secrets:
                val = secrets[key]
                if isinstance(val, (str, int, float, bool)) and key not in os.environ:
                    os.environ[str(key)] = str(val)
        except (StreamlitSecretNotFoundError, FileNotFoundError, RuntimeError):
            pass
    except Exception:
        pass


_sync_streamlit_secrets()

_PLACEHOLDER_PREFIXES = ("your_", "changeme", "replace_", "example", "<")


def _is_configured(value: str | None) -> bool:
    if not value:
        return False
    cleaned = value.strip()
    if not cleaned:
        return False
    lowered = cleaned.lower()
    return not any(lowered.startswith(prefix) for prefix in _PLACEHOLDER_PREFIXES)


@dataclass(frozen=True)
class Settings:
    """Strongly typed runtime settings loaded from environment variables."""

    # Paths
    project_root: Path = PROJECT_ROOT
    raw_data_dir: Path = PROJECT_ROOT / "data" / "raw"
    demo_data_dir: Path = PROJECT_ROOT / "data" / "demo"
    chroma_db_dir: Path = Path(
        os.getenv("CHROMA_DB_DIR", str(PROJECT_ROOT / "chroma_db"))
    )

    # AWS
    aws_access_key_id: str = os.getenv("AWS_ACCESS_KEY_ID", "")
    aws_secret_access_key: str = os.getenv("AWS_SECRET_ACCESS_KEY", "")
    aws_region: str = os.getenv("AWS_REGION", "us-east-1")
    s3_bucket: str = os.getenv("S3_BUCKET", "zomato-ai-data-lake")

    # Snowflake
    snowflake_account: str = os.getenv("SNOWFLAKE_ACCOUNT", "")
    snowflake_user: str = os.getenv("SNOWFLAKE_USER", "")
    snowflake_password: str = os.getenv("SNOWFLAKE_PASSWORD", "")
    snowflake_warehouse: str = os.getenv("SNOWFLAKE_WAREHOUSE", "ZOMATO_WH")
    snowflake_database: str = os.getenv("SNOWFLAKE_DATABASE", "ZOMATO_DB")
    snowflake_schema: str = os.getenv("SNOWFLAKE_SCHEMA", "GOLD")
    snowflake_role: str = os.getenv("SNOWFLAKE_ROLE", "ACCOUNTADMIN")

    # OpenAI & Groq
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    openai_chat_model: str = os.getenv("OPENAI_CHAT_MODEL", "gpt-4o-mini")
    openai_embed_model: str = os.getenv("OPENAI_EMBED_MODEL", "text-embedding-3-small")
    groq_api_key: str = os.getenv("GROQ_API_KEY", "")
    groq_model: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
    groq_base_url: str = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1")

    # Mode override: "auto" | "true" | "false"
    demo_mode_flag: str = os.getenv("DEMO_MODE", "auto").strip().lower()

    @property
    def has_aws_credentials(self) -> bool:
        return (
            _is_configured(self.aws_access_key_id)
            and _is_configured(self.aws_secret_access_key)
            and _is_configured(self.s3_bucket)
        )

    @property
    def has_snowflake_credentials(self) -> bool:
        return (
            _is_configured(self.snowflake_account)
            and _is_configured(self.snowflake_user)
            and _is_configured(self.snowflake_password)
        )

    @property
    def has_openai_credentials(self) -> bool:
        return _is_configured(self.openai_api_key)

    @property
    def has_groq_credentials(self) -> bool:
        return _is_configured(self.groq_api_key)

    @property
    def active_llm_provider(self) -> str:
        """Return 'groq', 'openai', or 'demo'."""
        if self.demo_mode_flag in {"1", "true", "yes"}:
            return "demo"
        if self.has_groq_credentials:
            return "groq"
        if self.has_openai_credentials:
            return "openai"
        return "demo"

    @property
    def active_chat_model(self) -> str:
        if self.active_llm_provider == "groq":
            return self.groq_model
        if self.active_llm_provider == "openai":
            return self.openai_chat_model
        return "demo-heuristic-v1"

    @property
    def is_demo_mode(self) -> bool:
        if self.demo_mode_flag in {"1", "true", "yes"}:
            return True
        if self.demo_mode_flag in {"0", "false", "no"}:
            return False
        return not (
            self.has_snowflake_credentials and self.active_llm_provider != "demo"
        )

    def ensure_directories(self) -> None:
        self.raw_data_dir.mkdir(parents=True, exist_ok=True)
        self.demo_data_dir.mkdir(parents=True, exist_ok=True)
        self.chroma_db_dir.mkdir(parents=True, exist_ok=True)


def get_settings() -> Settings:
    """Return a fresh Settings snapshot and ensure local directories exist."""
    settings = Settings()
    settings.ensure_directories()
    return settings
