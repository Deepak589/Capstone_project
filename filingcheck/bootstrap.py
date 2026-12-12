"""Composition root: the only module that builds concrete adapters.

`ProviderFactory` maps a config name to a builder. Factories are instances
(no global registry), so tests and apps can build their own without leaking
state. New providers are one `register()` call in a `default_*_factory()`.
"""

from __future__ import annotations

import atexit
import functools
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Generic, TypeVar

import httpx

from filingcheck.adapters.tracing.null import NullTracer
from filingcheck.config import Settings, llm_price_per_mtok
from filingcheck.domain.errors import ConfigurationError
from filingcheck.domain.llm import TokenMeter
from filingcheck.domain.ports import (
    Embedder,
    KeyValueCache,
    LLMPort,
    Retriever,
    SecFetcher,
    Tracer,
    Verifier,
)

if TYPE_CHECKING:
    from psycopg_pool import ConnectionPool

    from filingcheck.adapters.storage.chunk_store import PgVectorChunkStore
    from filingcheck.agents.claim_agent import ClaimAgent
    from filingcheck.application.ask import FilingAsker
    from filingcheck.application.claim_filter import ClaimFilter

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


def _build_plain_rag(settings: Settings) -> Verifier:
    from filingcheck.eval.baselines import PlainRAGVerifier

    llm = build_llm(settings, tracer=build_tracer(settings), cache=build_cache(settings))
    store = build_chunk_store(settings, build_embedder(settings))
    return PlainRAGVerifier(llm, store, as_of=settings.facts_as_of)


def _build_filingcheck_agent(settings: Settings) -> Verifier:
    """The full system: numeric path + research agent over the MCP tools, guards in code."""

    from filingcheck.agents.claim_agent import ClaimAgent

    return _build_agent(settings, ClaimAgent)


def _build_filingcheck_crag(settings: Settings) -> Verifier:
    """CRAG experiment: the same stores, tools and guards, a fixed grade-and-retry flow."""
    from filingcheck.agents.crag import CragVerifier

    return _build_agent(settings, CragVerifier)


def _build_agent(settings: Settings, cls: type[ClaimAgent]) -> Verifier:
    from filingcheck.adapters.llm.decorators import MeteredLLM
    from filingcheck.adapters.sec.company_resolver import SecCompanyResolver
    from filingcheck.adapters.storage.postgres import PostgresFactRepository
    from filingcheck.application.check_numeric import NumericVerifier
    from filingcheck.tools.filing_tools import FilingTools

    llm = build_llm(settings, tracer=build_tracer(settings), cache=build_cache(settings))
    pool = build_db_pool(settings)  # claims run in parallel in the API; share connections
    facts = PostgresFactRepository(settings.database_url, pool=pool)
    facts.create_schema()
    store = build_chunk_store(settings, build_embedder(settings), pool=pool)
    resolver = SecCompanyResolver(build_sec_fetcher(settings))
    as_of = settings.facts_as_of
    numeric = NumericVerifier(llm, resolver, facts, as_of=as_of)
    # HyDE runs inside the search tool: its tokens go on a meter the agent adds to the claim's cost
    meter = TokenMeter()
    tools = FilingTools(
        resolver,
        with_hyde(build_retriever(settings, store), settings, MeteredLLM(llm, meter)),
        store,
        facts,
        filings=store,
        as_of=as_of,
    )
    return cls(
        llm,
        numeric,
        tools,
        price_per_mtok=llm_price_per_mtok(settings.llm_model),
        max_cost_usd=settings.max_cost_per_claim_usd,
        meter=meter,
    )


def build_asker(settings: Settings) -> FilingAsker:
    """Filing Q&A over the same stores as the agent. No HyDE: the question is already a
    natural-language query, and HyDE adds an LLM call per question."""
    from filingcheck.adapters.sec.company_resolver import SecCompanyResolver
    from filingcheck.adapters.storage.postgres import PostgresFactRepository
    from filingcheck.application.ask import FilingAsker

    llm = build_llm(settings, tracer=build_tracer(settings), cache=build_cache(settings))
    pool = build_db_pool(settings)
    store = build_chunk_store(settings, build_embedder(settings), pool=pool)
    return FilingAsker(
        llm,
        SecCompanyResolver(build_sec_fetcher(settings)),
        build_retriever(settings, store),
        store,
        PostgresFactRepository(settings.database_url, pool=pool),
        price_per_mtok=llm_price_per_mtok(settings.llm_model),
        as_of=settings.facts_as_of,
    )


def build_claim_filter(settings: Settings) -> ClaimFilter:
    """Marks draft sentences with no checkable statement before any claim is verified."""
    from filingcheck.application.claim_filter import ClaimFilter

    llm = build_llm(settings, tracer=build_tracer(settings), cache=build_cache(settings))
    return ClaimFilter(llm, price_per_mtok=llm_price_per_mtok(settings.llm_model))


def default_verifier_factory() -> ProviderFactory[Verifier]:
    """Full system and baselines register here as they are built."""
    factory: ProviderFactory[Verifier] = ProviderFactory("verifier")
    factory.register("plain_llm", _build_plain_llm)
    factory.register("filingcheck", _build_filingcheck)
    factory.register("plain_rag", _build_plain_rag)
    factory.register("filingcheck_agent", _build_filingcheck_agent)
    factory.register("filingcheck_crag", _build_filingcheck_crag)
    return factory


def build_sec_fetcher(
    settings: Settings,
    *,
    cache_dir: Path | None = None,
    transport: httpx.BaseTransport | None = None,
    retry_delay_s: float = 1.0,
) -> SecFetcher:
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


def build_embedder(settings: Settings) -> Embedder:
    """One embedder per model name per process: the model is ~2 GB, loads once, and the API
    can warm the same instance the agent searches with. With EMBED_URL set, the model lives
    in the embedding service instead and this process only sends text."""
    return _embedder(settings.embed_model, settings.embed_url)


@functools.cache
def _embedder(model_name: str, url: str | None) -> Embedder:
    if url:
        from filingcheck.adapters.embedding.http import HttpEmbedder

        return HttpEmbedder(url, model_name)
    from filingcheck.adapters.embedding.sentence_transformer import SentenceTransformerEmbedder

    return SentenceTransformerEmbedder(model_name)


def build_db_pool(settings: Settings) -> ConnectionPool:
    """Opens now (fails early if Postgres is down); closed at process exit. `check` replaces
    connections Postgres dropped (restart, failover) before handing them out."""
    from psycopg_pool import ConnectionPool

    pool = ConnectionPool(
        settings.database_url,
        min_size=1,
        max_size=settings.db_pool_max,
        kwargs={"connect_timeout": 5},
        check=ConnectionPool.check_connection,
        open=True,
    )
    atexit.register(pool.close)
    return pool


def build_chunk_store(
    settings: Settings, embedder: Embedder, *, pool: ConnectionPool | None = None
) -> PgVectorChunkStore:
    """Creates the table and pgvector extension if missing (fails early if Postgres is down)."""
    from filingcheck.adapters.storage.chunk_store import PgVectorChunkStore

    store = PgVectorChunkStore(settings.database_url, embedder, pool=pool)
    store.create_schema()
    return store


def build_retriever(settings: Settings, store: PgVectorChunkStore | None = None) -> Retriever:
    """Hybrid search (dense + keyword, RRF), reranked only when RERANK_MODEL is set."""
    store = store or build_chunk_store(settings, build_embedder(settings))
    if not settings.rerank_model:
        return store
    from filingcheck.adapters.embedding.cross_encoder import CrossEncoderReranker
    from filingcheck.retrieval.search.rerank import RerankingRetriever

    return RerankingRetriever(store, CrossEncoderReranker(settings.rerank_model))


def with_hyde(retriever: Retriever, settings: Settings, llm: LLMPort) -> Retriever:
    """Wrap a retriever with HyDE unless HYDE is off."""
    if not settings.hyde:
        return retriever
    from filingcheck.retrieval.search.hyde import HydeRetriever

    return HydeRetriever(retriever, llm)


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
