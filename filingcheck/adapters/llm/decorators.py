"""Decorators around any LLMPort: retry, exact-match cache, tracing.

bootstrap.wrap_llm sets the order: traced(cached(retrying(provider))). Tracing is outermost so
cache hits are traced too; the cache sits outside retry so a hit never waits on a backoff.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Callable, Sequence

from pydantic import BaseModel, ValidationError

from filingcheck.domain.errors import ExternalServiceError
from filingcheck.domain.llm import LLMResult, Message, TokenMeter
from filingcheck.domain.ports import KeyValueCache, LLMPort, Tracer

log = logging.getLogger(__name__)

CACHE_VERSION = 2  # bump to invalidate every cached answer (e.g. after an adapter change)


class RetryingLLM:
    """Retries only errors marked retryable (429, 5xx, timeouts, bad JSON), with exponential
    backoff. Permanent errors (4xx, missing key) fail at once."""

    def __init__(
        self,
        inner: LLMPort,
        *,
        attempts: int = 4,
        base_delay_s: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if attempts < 1:
            raise ValueError("attempts must be >= 1")
        self._inner = inner
        self._attempts, self._base, self._sleep = attempts, base_delay_s, sleep

    def complete(
        self,
        messages: Sequence[Message],
        *,
        schema: type[BaseModel] | None = None,
        max_tokens: int = 1024,
        thinking: bool = True,
    ) -> LLMResult:
        for attempt in range(1, self._attempts + 1):
            try:
                return self._inner.complete(
                    messages, schema=schema, max_tokens=max_tokens, thinking=thinking
                )
            except ExternalServiceError as e:
                if not e.retryable or attempt == self._attempts:
                    raise
                delay = self._base * 2 ** (attempt - 1)
                log.info("LLM retry in %.1fs (attempt %d): %s", delay, attempt, e)
                self._sleep(delay)
        raise AssertionError("unreachable")


class CachedLLM:
    """Exact-match cache. The key is a hash of everything that can change the answer: model,
    every message, response schema, max_tokens and thinking. No similarity matching: two claims that
    differ by one digit must never share an answer. Only valid answers are stored."""

    def __init__(self, inner: LLMPort, cache: KeyValueCache, *, model: str) -> None:
        self._inner, self._cache, self._model = inner, cache, model

    def _key(
        self,
        messages: Sequence[Message],
        schema: type[BaseModel] | None,
        max_tokens: int,
        thinking: bool,
    ) -> str:
        payload = {
            "v": CACHE_VERSION,
            "model": self._model,
            "messages": [m.model_dump() for m in messages],
            "schema": schema.model_json_schema() if schema else None,
            "max_tokens": max_tokens,
            "thinking": thinking,
        }
        blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return f"filingcheck:llm:{hashlib.sha256(blob.encode()).hexdigest()}"

    def complete(
        self,
        messages: Sequence[Message],
        *,
        schema: type[BaseModel] | None = None,
        max_tokens: int = 1024,
        thinking: bool = True,
    ) -> LLMResult:
        key = self._key(messages, schema, max_tokens, thinking)
        hit = self._cache.get(key)
        if hit is not None:
            try:
                entry = json.loads(hit)
                raw = entry.pop("parsed")
                parsed = schema.model_validate(raw) if schema else None
                return LLMResult(**entry, parsed=parsed, cached=True)
            except (json.JSONDecodeError, ValidationError, KeyError, TypeError):
                log.warning("ignoring corrupt LLM cache entry %s", key)
        res = self._inner.complete(
            messages, schema=schema, max_tokens=max_tokens, thinking=thinking
        )
        entry = res.model_dump(mode="json", exclude={"cached", "parsed"})
        entry["parsed"] = res.parsed.model_dump(mode="json") if schema else None
        self._cache.set(key, json.dumps(entry))
        return res


class TracedLLM:
    """Sends one `generation` per call to the tracer: model, input, output, tokens, latency,
    cache flag and error. Errors are traced and re-raised."""

    def __init__(
        self, inner: LLMPort, tracer: Tracer, *, clock: Callable[[], float] = time.perf_counter
    ) -> None:
        self._inner, self._tracer, self._clock = inner, tracer, clock

    def complete(
        self,
        messages: Sequence[Message],
        *,
        schema: type[BaseModel] | None = None,
        max_tokens: int = 1024,
        thinking: bool = True,
    ) -> LLMResult:
        start = self._clock()
        res: LLMResult | None = None
        error: str | None = None
        try:
            res = self._inner.complete(
                messages, schema=schema, max_tokens=max_tokens, thinking=thinking
            )
            return res
        except Exception as e:
            error = f"{type(e).__name__}: {e}"
            raise
        finally:
            self._tracer.generation(
                "llm.complete",
                model=res.model if res else None,
                input=[m.model_dump() for m in messages],
                output=res.text if res else None,
                input_tokens=res.input_tokens if res else 0,
                output_tokens=res.output_tokens if res else 0,
                latency_s=self._clock() - start,
                cached=res.cached if res else False,
                error=error,
            )


class MeteredLLM:
    """Adds each call's tokens to a `TokenMeter`. Failed calls report no tokens."""

    def __init__(self, inner: LLMPort, meter: TokenMeter) -> None:
        self._inner, self._meter = inner, meter

    def complete(
        self,
        messages: Sequence[Message],
        *,
        schema: type[BaseModel] | None = None,
        max_tokens: int = 1024,
        thinking: bool = True,
    ) -> LLMResult:
        res = self._inner.complete(
            messages, schema=schema, max_tokens=max_tokens, thinking=thinking
        )
        self._meter.input_tokens += res.input_tokens
        self._meter.output_tokens += res.output_tokens
        return res
