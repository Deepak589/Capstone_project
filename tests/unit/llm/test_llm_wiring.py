from filingcheck.adapters.cache.redis import RedisCache
from filingcheck.adapters.llm.decorators import CachedLLM, RetryingLLM, TracedLLM
from filingcheck.adapters.tracing.langfuse import LangfuseTracer
from filingcheck.adapters.tracing.null import NullTracer
from filingcheck.bootstrap import ProviderFactory, build_cache, build_llm, build_tracer
from filingcheck.config import Settings
from filingcheck.domain.ports import LLMPort
from tests.fakes import FakeCache, FakeLLM, RecordingTracer


def _factory() -> ProviderFactory[LLMPort]:
    f: ProviderFactory[LLMPort] = ProviderFactory("LLM provider")
    f.register("fake", lambda s: FakeLLM())
    return f


def test_llm_stack_is_traced_cached_retrying_provider() -> None:
    tracer, cache = RecordingTracer(), FakeCache()
    llm = build_llm(
        Settings(llm_provider="fake"), llm_factory=_factory(), tracer=tracer, cache=cache
    )
    assert isinstance(llm, TracedLLM)
    assert isinstance(llm._inner, CachedLLM)
    assert isinstance(llm._inner._inner, RetryingLLM)
    assert isinstance(llm._inner._inner._inner, FakeLLM)


def test_llm_stack_has_no_cache_layer_without_a_cache() -> None:
    llm = build_llm(Settings(llm_provider="fake"), llm_factory=_factory(), tracer=NullTracer())
    assert isinstance(llm, TracedLLM)
    assert isinstance(llm._inner, RetryingLLM)


def test_cache_off_without_redis_url_and_redis_with_it() -> None:
    assert build_cache(Settings(redis_url=None)) is None
    assert isinstance(build_cache(Settings(redis_url="redis://localhost:1/0")), RedisCache)


def test_tracer_is_null_without_langfuse_keys() -> None:
    s = Settings(langfuse_public_key=None, langfuse_secret_key=None)
    assert isinstance(build_tracer(s), NullTracer)


def test_tracer_is_langfuse_with_keys() -> None:
    s = Settings(langfuse_public_key="pk-lf-x", langfuse_secret_key="sk-lf-x")
    assert isinstance(build_tracer(s), LangfuseTracer)
