"""LLM cache against real Redis (docker compose: port 6380; CI: REDIS_URL)."""

import time
import uuid
from collections.abc import Iterator

import pytest
import redis

from filingcheck.adapters.cache.redis import RedisCache
from filingcheck.adapters.llm.decorators import CachedLLM
from filingcheck.bootstrap import build_cache
from filingcheck.config import Settings
from filingcheck.domain.llm import Message
from tests.fakes import FakeLLM

URL = Settings().redis_url or "redis://localhost:6380/0"


@pytest.fixture
def client() -> Iterator[redis.Redis]:
    c = redis.Redis.from_url(URL, decode_responses=True)
    before = set(c.scan_iter("filingcheck:llm:*"))
    yield c
    new = set(c.scan_iter("filingcheck:llm:*")) - before
    if new:
        c.delete(*new)


def test_llm_answer_is_cached_in_redis_and_survives_a_new_process(client: redis.Redis) -> None:
    msgs = [Message(role="user", content=f"claim {uuid.uuid4()}")]
    inner = FakeLLM("answer")
    first = CachedLLM(inner, RedisCache(client), model="m").complete(msgs)
    # A second CachedLLM with a new connection stands in for a second process.
    other = redis.Redis.from_url(URL, decode_responses=True)
    second = CachedLLM(FakeLLM("different"), RedisCache(other), model="m").complete(msgs)
    assert not first.cached and second.cached
    assert second.text == "answer"
    assert len(inner.calls) == 1


def test_unreachable_redis_is_a_fast_miss_not_an_error() -> None:
    cache = build_cache(Settings(redis_url="redis://localhost:1/0"))
    assert cache is not None
    llm = CachedLLM(FakeLLM("answer"), cache, model="m")
    start = time.perf_counter()
    res = llm.complete([Message(role="user", content="x")])
    assert res.text == "answer" and not res.cached
    assert time.perf_counter() - start < 1.0  # a dead cache must not slow every LLM call
