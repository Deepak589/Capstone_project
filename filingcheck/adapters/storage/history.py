"""Adapter: `HistoryStore` on PostgreSQL. One `history` table; the request and result are
JSONB as the API returned them. Rows go with the user (ON DELETE CASCADE). Every query is
scoped by user_id, so one user can never read or delete another's entry.
psycopg errors become `ExternalServiceError` and never escape.
"""

from __future__ import annotations

from contextlib import AbstractContextManager
from datetime import date
from typing import Any, Literal

import psycopg
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from filingcheck.adapters.storage.connection import connection
from filingcheck.domain.accounts import HistoryEntry, HistoryItem, Usage

_SCHEMA = """
CREATE TABLE IF NOT EXISTS history (
    id         bigserial   PRIMARY KEY,
    user_id    bigint      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    kind       text        NOT NULL CHECK (kind IN ('check', 'ask')),
    title      text        NOT NULL,
    summary    text        NOT NULL,
    request    jsonb       NOT NULL,
    result     jsonb       NOT NULL,
    cost_usd   double precision NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS history_user_created ON history (user_id, created_at DESC);
"""
_ITEM = "id, kind, title, summary, cost_usd, created_at"


def _item(row: tuple[Any, ...]) -> dict[str, Any]:
    return dict(zip(_ITEM.split(", "), row, strict=False))


class PostgresHistoryStore:
    def __init__(
        self, dsn: str, *, connect_timeout_s: int = 5, pool: ConnectionPool | None = None
    ) -> None:
        self._dsn, self._timeout, self._pool = dsn, connect_timeout_s, pool

    def _connect(self) -> AbstractContextManager[psycopg.Connection]:
        return connection(self._dsn, self._pool, self._timeout)

    def create_schema(self) -> None:
        """Needs the `users` table: create the user store's schema first."""
        with self._connect() as conn:
            conn.execute(_SCHEMA)

    def add(
        self,
        user_id: int,
        kind: Literal["check", "ask"],
        *,
        title: str,
        summary: str,
        request: dict[str, Any],
        result: dict[str, Any],
        cost_usd: float,
    ) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "INSERT INTO history (user_id, kind, title, summary, request, result, cost_usd)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
                (user_id, kind, title, summary, Jsonb(request), Jsonb(result), cost_usd),
            ).fetchone()
        assert row is not None
        return int(row[0])

    def recent(self, user_id: int, *, limit: int) -> list[HistoryItem]:
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {_ITEM} FROM history WHERE user_id = %s"
                " ORDER BY created_at DESC, id DESC LIMIT %s",
                (user_id, limit),
            ).fetchall()
        return [HistoryItem(**_item(r)) for r in rows]

    def get(self, user_id: int, entry_id: int) -> HistoryEntry | None:
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT {_ITEM}, request, result FROM history WHERE user_id = %s AND id = %s",
                (user_id, entry_id),
            ).fetchone()
        if row is None:
            return None
        return HistoryEntry(**_item(row), request=row[-2], result=row[-1])

    def delete(self, user_id: int, entry_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM history WHERE user_id = %s AND id = %s", (user_id, entry_id)
            )
            return cur.rowcount > 0

    def clear(self, user_id: int) -> int:
        with self._connect() as conn:
            return conn.execute("DELETE FROM history WHERE user_id = %s", (user_id,)).rowcount

    def usage(self, user_id: int, *, since: date) -> Usage:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT count(*) FILTER (WHERE kind = 'check'),"
                " count(*) FILTER (WHERE kind = 'ask'), coalesce(sum(cost_usd), 0)"
                " FROM history WHERE user_id = %s AND created_at >= %s",
                (user_id, since),
            ).fetchone()
        assert row is not None
        return Usage(since=since, checks=row[0], questions=row[1], cost_usd=float(row[2]))
