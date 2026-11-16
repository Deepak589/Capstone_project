"""Settings loaded from environment / .env. The only place env vars are read."""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    sec_user_agent: str = Field(default="", description="Name and email, required by SEC")
    sec_max_rps: float = Field(default=8.0, gt=0, le=10)  # SEC limit is 10 req/s
    sec_cache_dir: Path = Path("data/cache/sec")
    sec_timeout_s: float = Field(default=30.0, gt=0)

    llm_provider: str = "anthropic"
    llm_model: str = "claude-haiku-5-5"
    anthropic_api_key: SecretStr | None = None
    llm_timeout_s: float = Field(default=60.0, gt=0)
    # Eval splits results at this date: the model may remember numbers published before it.
    llm_training_cutoff: date | None = None
    # Numeric verifier sees only facts filed on or before this date (eval: the test set's
    # snapshot date, set by `eval --as-of`). None = everything stored, the product default.
    facts_as_of: date | None = None

    log_level: str = "INFO"
    log_json: bool = True

    database_url: str = "postgresql://filingcheck:filingcheck@localhost:5433/filingcheck"

    # LLM answer cache. Unset = no cache. Compose publishes Redis on 6380.
    redis_url: str | None = None

    langfuse_host: str = "http://localhost:3000"
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
