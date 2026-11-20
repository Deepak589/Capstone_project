from collections.abc import Sequence

import pytest
from pydantic import BaseModel

from filingcheck.adapters.llm.decorators import CachedLLM, RetryingLLM, TracedLLM
from filingcheck.domain.errors import LLMError, LLMOutputInvalidError, RateLimitedError
from filingcheck.domain.llm import LLMResult, Message
from tests.fakes import FakeCache, FakeClock, RecordingTracer

MSGS = [Message(role="system", content="judge"), Message(role="user", content="claim")]


class _Answer(BaseModel):
    label: str


class ScriptedLLM:
    """Raises the queued errors first, then answers."""

    def __init__(
        self, errors: Sequence[Exception] = (), text: str = '{"label": "refuted"}'
    ) -> None:
        self.errors = list(errors)
        self.text = text
        self.calls = 0
        self.thinking: list[bool] = []

    def complete(
        self,
        messages: Sequence[Message],
        *,
        schema: type[BaseModel] | None = None,
        max_tokens: int = 1024,
        thinking: bool = True,
    ) -> LLMResult:
        self.calls += 1
        self.thinking.append(thinking)
        if self.errors:
            raise self.errors.pop(0)
        parsed = schema.model_validate_json(self.text) if schema else None
        return LLMResult(text=self.text, parsed=parsed, model="m", input_tokens=7, output_tokens=3)


# --- retry -----------------------------------------------------------------


def test_retry_retries_retryable_errors_with_exponential_backoff() -> None:
    clock = FakeClock()
    inner = ScriptedLLM([RateLimitedError(), LLMError("5xx", retryable=True)])
    res = RetryingLLM(inner, attempts=3, base_delay_s=2.0, sleep=clock.sleep).complete(MSGS)
    assert res.text and inner.calls == 3
    assert clock.sleeps == [2.0, 4.0]


def test_retry_does_not_retry_permanent_errors() -> None:
    inner = ScriptedLLM([LLMError("400 bad request", retryable=False)])
    with pytest.raises(LLMError):
        RetryingLLM(inner, sleep=FakeClock().sleep).complete(MSGS)
    assert inner.calls == 1


def test_retry_gives_up_after_the_last_attempt() -> None:
    inner = ScriptedLLM([RateLimitedError()] * 5)
    with pytest.raises(RateLimitedError):
        RetryingLLM(inner, attempts=2, sleep=FakeClock().sleep).complete(MSGS)
    assert inner.calls == 2


def test_retry_rejects_zero_attempts() -> None:
    with pytest.raises(ValueError):
        RetryingLLM(ScriptedLLM(), attempts=0)


# --- cache -----------------------------------------------------------------


def test_cache_hit_skips_the_llm_and_is_flagged() -> None:
    inner, cache = ScriptedLLM(), FakeCache()
    llm = CachedLLM(inner, cache, model="claude-x")
    first = llm.complete(MSGS, schema=_Answer)
    second = llm.complete(MSGS, schema=_Answer)
    assert inner.calls == 1
    assert not first.cached and second.cached
    assert second.parsed == _Answer(label="refuted")
    assert (second.text, second.input_tokens, second.output_tokens) == (first.text, 7, 3)


@pytest.mark.parametrize(
    "change",
    [
        {"messages": [Message(role="user", content="other claim")]},
        {"schema": None},
        {"max_tokens": 50},
    ],
)
def test_cache_key_covers_messages_schema_and_max_tokens(change: dict[str, object]) -> None:
    inner = ScriptedLLM()
    llm = CachedLLM(inner, FakeCache(), model="claude-x")
    llm.complete(MSGS, schema=_Answer)
    kwargs: dict[str, object] = {"messages": MSGS, "schema": _Answer, "max_tokens": 1024}
    kwargs.update(change)
    llm.complete(**kwargs)  # type: ignore[arg-type]
    assert inner.calls == 2


def test_cache_key_covers_the_model() -> None:
    inner, cache = ScriptedLLM(), FakeCache()
    CachedLLM(inner, cache, model="a").complete(MSGS)
    CachedLLM(inner, cache, model="b").complete(MSGS)
    assert inner.calls == 2


def test_cache_never_stores_errors() -> None:
    inner, cache = ScriptedLLM([LLMOutputInvalidError("bad")]), FakeCache()
    llm = CachedLLM(inner, cache, model="m")
    with pytest.raises(LLMOutputInvalidError):
        llm.complete(MSGS, schema=_Answer)
    assert cache.data == {}
    assert not llm.complete(MSGS, schema=_Answer).cached


def test_corrupt_cache_entry_is_a_miss_and_gets_replaced() -> None:
    inner, cache = ScriptedLLM(), FakeCache()
    llm = CachedLLM(inner, cache, model="m")
    llm.complete(MSGS, schema=_Answer)
    (key,) = cache.data
    cache.data[key] = "{not json"
    assert not llm.complete(MSGS, schema=_Answer).cached
    assert inner.calls == 2
    assert llm.complete(MSGS, schema=_Answer).cached


# --- tracing ---------------------------------------------------------------


def test_trace_records_model_usage_latency_and_cache_flag() -> None:
    clock, tracer = FakeClock(), RecordingTracer()

    class _Slow(ScriptedLLM):
        def complete(self, *a: object, **k: object) -> LLMResult:  # type: ignore[override]
            clock.advance(1.5)
            return super().complete(*a, **k)  # type: ignore[arg-type]

    TracedLLM(_Slow(), tracer, clock=clock.now).complete(MSGS)
    (gen,) = tracer.generations
    assert gen["name"] == "llm.complete"
    assert gen["model"] == "m"
    assert gen["input_tokens"] == 7 and gen["output_tokens"] == 3
    assert gen["latency_s"] == pytest.approx(1.5)
    assert gen["cached"] is False and gen["error"] is None
    assert gen["input"] == [m.model_dump() for m in MSGS]


def test_trace_records_errors_and_reraises() -> None:
    tracer = RecordingTracer()
    with pytest.raises(LLMError):
        TracedLLM(ScriptedLLM([LLMError("down")]), tracer).complete(MSGS)
    (gen,) = tracer.generations
    assert gen["error"] == "LLMError: down"


def test_cache_hit_works_without_a_schema() -> None:
    inner = ScriptedLLM(text="plain text")
    llm = CachedLLM(inner, FakeCache(), model="m")
    llm.complete(MSGS)
    hit = llm.complete(MSGS)
    assert hit.cached and hit.text == "plain text" and hit.parsed is None
    assert inner.calls == 1


def test_cache_key_covers_thinking() -> None:
    inner = ScriptedLLM()
    llm = CachedLLM(inner, FakeCache(), model="m")
    llm.complete(MSGS)
    llm.complete(MSGS, thinking=False)
    assert inner.calls == 2


def test_decorators_pass_thinking_through() -> None:
    inner = ScriptedLLM()
    llm = TracedLLM(CachedLLM(RetryingLLM(inner), FakeCache(), model="m"), RecordingTracer())
    llm.complete(MSGS, thinking=False)
    assert inner.thinking == [False]


def test_metered_llm_adds_up_tokens_across_calls_until_reset() -> None:
    from filingcheck.adapters.llm.decorators import MeteredLLM
    from filingcheck.domain.llm import Message, TokenMeter
    from tests.fakes import QueuedLLM

    meter = TokenMeter()
    llm = MeteredLLM(QueuedLLM(["a", "b", "c"]), meter)  # fake: 7 in, 3 out per call
    msg = [Message(role="user", content="q")]
    assert llm.complete(msg).text == "a"
    llm.complete(msg)
    assert (meter.input_tokens, meter.output_tokens) == (14, 6)
    meter.reset()
    llm.complete(msg)
    assert (meter.input_tokens, meter.output_tokens) == (7, 3)
