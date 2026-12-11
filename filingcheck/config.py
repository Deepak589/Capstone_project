"""Settings loaded from environment / .env. The only place env vars are read."""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from filingcheck.domain.errors import ConfigurationError

# USD per 1M tokens (input, output), from the Anthropic price list. Needed for the per-claim
# spend cap; a model not listed here cannot run the agent until its price is added.
LLM_PRICE_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.0, 10.0),
}


def llm_price_per_mtok(model: str) -> tuple[float, float]:
    try:
        return LLM_PRICE_PER_MTOK[model]
    except KeyError:
        raise ConfigurationError(
            f"no price for model {model!r}; add it to LLM_PRICE_PER_MTOK"
        ) from None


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
    # Agent stops calling the LLM once one claim has cost this much (all calls, numeric included).
    max_cost_per_claim_usd: float = Field(default=0.05, gt=0)

    log_level: str = "INFO"
    log_json: bool = True

    database_url: str = "postgresql://filingcheck:filingcheck@localhost:5433/filingcheck"
    # Local sentence-transformers model for filing chunks (BGE-M3 dense, 1024 dims).
    embed_model: str = "BAAI/bge-m3"
    # BGE-M3 embedding service (`filingcheck.api.embed_service`). Unset = load the model in this
    # process. Set it when API replicas should stay small, e.g. EMBED_URL=http://embed:8001
    embed_url: str | None = None
    # Cross-encoder over the fused candidates. Unset = no reranking. Off by default: on the
    # 17 Nov pilot eval it lowered Recall@8 (e.g. plain 57% -> 46%); cause not yet diagnosed.
    # Set RERANK_MODEL=BAAI/bge-reranker-v2-m3 to switch it on.
    rerank_model: str | None = None
    # HyDE: one cheap LLM call per search adds a hypothetical-passage query (17 Nov pilot eval:
    # product Recall@8 80% -> 87%). HYDE=false turns it off.
    hyde: bool = True

    # API: comma-separated keys for the X-API-Key header. Unset = every check is refused.
    api_keys: SecretStr | None = None
    api_rate_per_min: int = Field(default=10, gt=0)  # per key; a check is <= 10 claims
    claim_workers: int = Field(default=4, gt=0)  # claims verified at once, across requests
    db_pool_max: int = Field(default=10, gt=0)  # keep >= claim_workers

    # LLM answer cache. Unset = no cache. Compose publishes Redis on 6380.
    redis_url: str | None = None

    langfuse_host: str = "http://localhost:3000"
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
