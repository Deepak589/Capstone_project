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
from filingcheck.domain.ports import JsonFetcher, KeyValueCache, LLMPort, Tracer, Verifier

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


def build_tracer(settings: Settings) -> Tracer:
    """Langfuse when both keys are set, else a tracer that records nothing."""
    secret = settings.langfuse_secret_key
    if not (settings.langfuse_public_key and secret and secret.get_secret_value()):
        return NullTracer()
    from langfuse import Langfuse

    from filingcheck.adapters.tracing.langfuse import LangfuseTracer

    client = Langfuse(
        public_key=settings.langfuse_public_key,
        secret_key=secret.get_secret_value(),
        host=settings.langfuse_host,
    )
    return LangfuseTracer(client)


def build_cache(settings: Settings) -> KeyValueCache | None:
    """Redis when REDIS_URL is set. Short timeouts: a slow cache must not slow a check."""
    if not settings.redis_url:
        return None
    import redis

    from filingcheck.adapters.cache.redis import RedisCache

    client = redis.Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_connect_timeout=0.5,
        socket_timeout=0.5,
    )
    return RedisCache(client)


def build_llm(
    settings: Settings,
    *,
    llm_factory: ProviderFactory[LLMPort] | None = None,
    tracer: Tracer | None = None,
    cache: KeyValueCache | None = None,
) -> LLMPort:
    """traced(cached(retrying(provider))). Tracing outermost so cache hits are traced; the cache
    sits outside retry so a hit never waits on a backoff. No cache layer when `cache` is None."""
    from filingcheck.adapters.llm.decorators import CachedLLM, RetryingLLM, TracedLLM

    llm: LLMPort = RetryingLLM(
        (llm_factory or default_llm_factory()).create(settings.llm_provider, settings)
    )
    if cache is not None:
        llm = CachedLLM(llm, cache, model=f"{settings.llm_provider}:{settings.llm_model}")
    return TracedLLM(llm, tracer or NullTracer())


def _build_plain_llm(settings: Settings) -> Verifier:
    from filingcheck.eval.baselines import PlainLLMVerifier

    llm = build_llm(settings, tracer=build_tracer(settings), cache=build_cache(settings))
    return PlainLLMVerifier(llm)


def _build_filingcheck(settings: Settings) -> Verifier:
    from filingcheck.adapters.sec.company_resolver import SecCompanyResolver
    from filingcheck.adapters.storage.postgres import PostgresFactRepository
    from filingcheck.application.check_numeric import NumericVerifier

    llm = build_llm(settings, tracer=build_tracer(settings), cache=build_cache(settings))
    repo = PostgresFactRepository(settings.database_url)
    repo.create_schema()  # fail here, before any paid LLM call, if the database is down
    resolver = SecCompanyResolver(build_sec_fetcher(settings))
    return NumericVerifier(llm, resolver, repo, as_of=settings.facts_as_of)


def default_verifier_factory() -> ProviderFactory[Verifier]:
    """Full system and baselines register here as they are built."""
    factory: ProviderFactory[Verifier] = ProviderFactory("verifier")
    factory.register("plain_llm", _build_plain_llm)
    factory.register("filingcheck", _build_filingcheck)
    return factory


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
    tracer = build_tracer(settings)
    llm = build_llm(settings, llm_factory=llm_factory, tracer=tracer, cache=build_cache(settings))
    return Container(settings=settings, llm=llm, tracer=tracer)
