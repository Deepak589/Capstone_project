"""Adapter: Redis -> KeyValueCache. Fails open: any Redis error is logged and treated as a
miss, so a Redis outage costs money (cache misses) but never fails a check."""

from __future__ import annotations

import logging
from typing import Any

import redis

log = logging.getLogger(__name__)


class RedisCache:
    def __init__(self, client: Any) -> None:
        self._client = client  # redis.Redis(decode_responses=True)

    def get(self, key: str) -> str | None:
        try:
            value = self._client.get(key)
        except redis.RedisError as e:
            log.warning("redis get failed, treating as miss: %s", e)
            return None
        return None if value is None else str(value)

    def set(self, key: str, value: str) -> None:
        try:
            self._client.set(key, value)
        except redis.RedisError as e:
            log.warning("redis set failed, not cached: %s", e)
