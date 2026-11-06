import redis

from filingcheck.adapters.cache.redis import RedisCache
from filingcheck.adapters.tracing.langfuse import LangfuseTracer
from filingcheck.adapters.tracing.null import NullTracer


class _FakeRedis:
    def __init__(self, fail: bool = False) -> None:
        self.data: dict[str, str] = {}
        self.fail = fail

    def get(self, key: str) -> str | None:
        if self.fail:
            raise redis.ConnectionError("refused")
        return self.data.get(key)

    def set(self, key: str, value: str) -> None:
        if self.fail:
            raise redis.ConnectionError("refused")
        self.data[key] = value


def test_redis_cache_round_trips() -> None:
    cache = RedisCache(_FakeRedis())
    cache.set("k", "v")
    assert cache.get("k") == "v"
    assert cache.get("missing") is None


def test_redis_cache_fails_open_when_redis_is_down() -> None:
    cache = RedisCache(_FakeRedis(fail=True))
    cache.set("k", "v")  # no exception
    assert cache.get("k") is None


class _FakeLangfuse:
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.fail = fail

    def generation(self, **kw: object) -> None:
        if self.fail:
            raise RuntimeError("langfuse down")
        self.calls.append(("generation", kw))

    def event(self, **kw: object) -> None:
        if self.fail:
            raise RuntimeError("langfuse down")
        self.calls.append(("event", kw))


def test_langfuse_tracer_sends_generation_with_usage_and_metadata() -> None:
    client = _FakeLangfuse()
    LangfuseTracer(client).generation(
        "llm.complete",
        model="claude-x",
        input=[{"role": "user", "content": "c"}],
        output="{}",
        input_tokens=7,
        output_tokens=3,
        latency_s=1.2,
        cached=True,
        error=None,
    )
    ((kind, kw),) = client.calls
    assert kind == "generation"
    assert kw["name"] == "llm.complete" and kw["model"] == "claude-x"
    assert kw["usage_details"] == {"input": 7, "output": 3}
    assert kw["metadata"] == {"latency_s": 1.2, "cached": True, "error": None}
    assert kw["level"] == "DEFAULT"


def test_langfuse_tracer_marks_errors_and_never_raises() -> None:
    client = _FakeLangfuse()
    LangfuseTracer(client).generation("llm.complete", model="m", error="LLMError: down")
    assert client.calls[0][1]["level"] == "ERROR"
    LangfuseTracer(_FakeLangfuse(fail=True)).generation("x", model="m")
    LangfuseTracer(_FakeLangfuse(fail=True)).event("x", a=1)


def test_langfuse_tracer_event() -> None:
    client = _FakeLangfuse()
    LangfuseTracer(client).event("ingest.done", tickers=41)
    assert client.calls == [("event", {"name": "ingest.done", "metadata": {"tickers": 41}})]


def test_null_tracer_accepts_generations() -> None:
    NullTracer().generation("x", model="m")
