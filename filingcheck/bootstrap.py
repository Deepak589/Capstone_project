"""Composition root: the only module that builds concrete adapters.

`ProviderFactory` maps a config name to a builder. Factories are instances
(no global registry), so tests and apps can build their own without leaking
state. New providers are one `register()` call in a `default_*_factory()`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Generic, TypeVar

import httpx

from filingcheck.adapters.tracing.null import NullTracer
from filingcheck.config import Settings
from filingcheck.domain.errors import ConfigurationError
from filingcheck.domain.ports import JsonFetcher, LLMPort, Tracer, Verifier

T = TypeVar("T")
Builder = Callable[[Settings], T]


class ProviderFactory(Generic[T]):
    def __init__(self, kind: str) -> None:
        self._kind = kind
        self._builders: dict[str, Builder[T]] = {}

    def register(self, name: str, builder: Builder[T]) -> None:
        if name in self._builders:
            raise ConfigurationError(f"{self._kind} {name!r} is already registered")
        self._builders[name] = builder

    def create(self, name: str, settings: Settings) -> T:
        try:
            builder = self._builders[name]
        except KeyError:
            known = ", ".join(self.names()) or "none"
            raise ConfigurationError(f"unknown {self._kind} {name!r} (known: {known})") from None
        return builder(settings)

    def names(self) -> list[str]:
        return sorted(self._builders)


def _build_anthropic(settings: Settings) -> LLMPort:
    import anthropic

    from filingcheck.adapters.llm.anthropic import AnthropicLLM

    if settings.anthropic_api_key is None or not settings.anthropic_api_key.get_secret_value():
        raise ConfigurationError("ANTHROPIC_API_KEY is not set")
    client = anthropic.Anthropic(
        api_key=settings.anthropic_api_key.get_secret_value(),
        timeout=settings.llm_timeout_s,
        max_retries=0,  # retries are our decision (RetryingLLM decorator), not the SDK's
    )
    return AnthropicLLM(client, settings.llm_model)


def default_llm_factory() -> ProviderFactory[LLMPort]:
    factory: ProviderFactory[LLMPort] = ProviderFactory("LLM provider")
    factory.register("anthropic", _build_anthropic)
    return factory


def default_verifier_factory() -> ProviderFactory[Verifier]:
    """Full system and baselines register here as they are built (Sprint 1+)."""
    return ProviderFactory("verifier")


def build_sec_fetcher(
    settings: Settings,
    *,
    cache_dir: Path | None = None,
    transport: httpx.BaseTransport | None = None,
    retry_delay_s: float = 1.0,
) -> JsonFetcher:
    """retry -> rate limit -> disk cache -> HTTP. Cache hits skip the rate limiter's
    network cost but still pass through it; retries re-enter the rate limiter."""
    from filingcheck.adapters.sec.decorators import (
        CachedFetcher,
        RateLimitedFetcher,
        RetryingFetcher,
    )
    from filingcheck.adapters.sec.http_client import SecHttpClient

    http = SecHttpClient(
        settings.sec_user_agent, timeout_s=settings.sec_timeout_s, transport=transport
    )
    cached = CachedFetcher(http, cache_dir or settings.sec_cache_dir)
    limited = RateLimitedFetcher(cached, settings.sec_max_rps)
    return RetryingFetcher(limited, base_delay_s=retry_delay_s)


@dataclass(frozen=True)
class Container:
    settings: Settings
    llm: LLMPort
    tracer: Tracer


def build_container(
    settings: Settings,
    *,
    llm_factory: ProviderFactory[LLMPort] | None = None,
) -> Container:
    llms = llm_factory or default_llm_factory()
    return Container(
        settings=settings,
        llm=llms.create(settings.llm_provider, settings),
        tracer=NullTracer(),
    )
