"""One way to get a Postgres connection for the storage adapters: from a shared pool when
the app gives one (the API), else a fresh connection per call (CLI, ingest, eval).
psycopg and pool errors (including a pool wait timeout) become `ExternalServiceError`."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from psycopg_pool import ConnectionPool

from filingcheck.domain.errors import ExternalServiceError


@contextmanager
def connection(
    dsn: str, pool: ConnectionPool | None, timeout_s: int
) -> Iterator[psycopg.Connection]:
    try:
        if pool is not None:
            with pool.connection(timeout=timeout_s) as conn:
                yield conn
        else:
            with psycopg.connect(dsn, connect_timeout=timeout_s) as conn:
                yield conn
    except psycopg.Error as e:
        raise ExternalServiceError(f"postgres: {e}", service="postgres") from e
