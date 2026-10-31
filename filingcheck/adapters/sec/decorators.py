"""Decorators around any JsonFetcher: retry, rate limit, disk cache.

Each adds one behaviour and keeps the same interface, so they stack in any
order. bootstrap.build_sec_fetcher sets the order: retry(rate_limit(cache(http))).
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

from filingcheck.domain.errors import ExternalServiceError
from filingcheck.domain.ports import JsonDict, JsonFetcher

log = logging.getLogger(__name__)

SEC_MAX_RPS = 10


class RateLimitedFetcher:
    """Spaces calls to at most `max_per_second` (SEC fair-access limit: 10/s)."""

    def __init__(
        self,
        inner: JsonFetcher,
        max_per_second: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not 0 < max_per_second <= SEC_MAX_RPS:
            raise ValueError(f"max_per_second must be in (0, {SEC_MAX_RPS}]")
        self._inner = inner
        self._interval = 1.0 / max_per_second
        self._clock, self._sleep = clock, sleep
        self._last: float | None = None
        self._lock = threading.Lock()

    def get_json(self, url: str) -> JsonDict:
        with self._lock:
            now = self._clock()
            if self._last is not None:
                wait = self._interval - (now - self._last)
                if wait > 0:
                    self._sleep(wait)
            self._last = self._clock()
        return self._inner.get_json(url)


class CachedFetcher:
    """Caches successful responses on disk, keyed by URL hash. Errors are never cached."""

    def __init__(
        self,
        inner: JsonFetcher,
        cache_dir: Path,
        *,
        ttl_s: float | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._inner = inner
        self._dir = cache_dir
        self._dir.mkdir(parents=True, exist_ok=True)
        self._ttl, self._clock = ttl_s, clock

    def _path(self, url: str) -> Path:
        return self._dir / f"{hashlib.sha256(url.encode()).hexdigest()}.json"

    def get_json(self, url: str) -> JsonDict:
        path = self._path(url)
        if path.exists():
            try:
                entry = json.loads(path.read_text())
                fresh = self._ttl is None or self._clock() - entry["fetched_at"] <= self._ttl
                if fresh and entry.get("url") == url:
                    data: JsonDict = entry["data"]
                    return data
            except (json.JSONDecodeError, KeyError, TypeError):
                log.warning("ignoring corrupt cache entry %s", path.name)
        data = self._inner.get_json(url)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"url": url, "fetched_at": self._clock(), "data": data}))
        tmp.replace(path)  # atomic: a crash never leaves a half-written entry
        return data


class RetryingFetcher:
    """Retries only errors marked retryable, with exponential backoff."""

    def __init__(
        self,
        inner: JsonFetcher,
        *,
        attempts: int = 3,
        base_delay_s: float = 1.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if attempts < 1:
            raise ValueError("attempts must be >= 1")
        self._inner = inner
        self._attempts, self._base, self._sleep = attempts, base_delay_s, sleep

    def get_json(self, url: str) -> JsonDict:
        for attempt in range(1, self._attempts + 1):
            try:
                return self._inner.get_json(url)
            except ExternalServiceError as e:
                if not e.retryable or attempt == self._attempts:
                    raise
                delay = self._base * 2 ** (attempt - 1)
                log.info("retrying %s in %.1fs (attempt %d): %s", url, delay, attempt, e)
                self._sleep(delay)
        raise AssertionError("unreachable")
