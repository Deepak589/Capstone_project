"""Adapter: `UserStore` on PostgreSQL. Two tables, `users` and `sessions`.

Emails are stored already normalised (lower case); the UNIQUE constraint (ON CONFLICT DO
NOTHING) turns a duplicate or a sign-up race into EmailTakenError. Expiry is checked in SQL
with the database clock. psycopg errors become `ExternalServiceError` and never escape.
"""

from __future__ import annotations

from contextlib import AbstractContextManager

import psycopg
from psycopg_pool import ConnectionPool

from filingcheck.adapters.storage.connection import connection
from filingcheck.domain.accounts import User
from filingcheck.domain.errors import EmailTakenError

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            bigserial PRIMARY KEY,
    email         text        NOT NULL UNIQUE,
    password_hash text        NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash text        PRIMARY KEY,
    user_id    bigint      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
"""


class PostgresUserStore:
    def __init__(
        self, dsn: str, *, connect_timeout_s: int = 5, pool: ConnectionPool | None = None
    ) -> None:
        self._dsn, self._timeout, self._pool = dsn, connect_timeout_s, pool

    def _connect(self) -> AbstractContextManager[psycopg.Connection]:
        return connection(self._dsn, self._pool, self._timeout)

    def create_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(_SCHEMA)

    def create_user(self, email: str, password_hash: str) -> User:
        with self._connect() as conn:
            row = conn.execute(
                "INSERT INTO users (email, password_hash) VALUES (%s, %s) "
                "ON CONFLICT (email) DO NOTHING RETURNING id",
                (email, password_hash),
            ).fetchone()
        if row is None:
            raise EmailTakenError(email)
        return User(id=row[0], email=email)

    def get_credentials(self, email: str) -> tuple[User, str] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, email, password_hash FROM users WHERE email = %s", (email,)
            ).fetchone()
        return None if row is None else (User(id=row[0], email=row[1]), row[2])

    def create_session(self, user_id: int, token_hash: str, *, ttl_s: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO sessions (token_hash, user_id, expires_at) "
                "VALUES (%s, %s, now() + make_interval(secs => %s))",
                (token_hash, user_id, ttl_s),
            )

    def user_for_session(self, token_hash: str) -> User | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT u.id, u.email FROM sessions s JOIN users u ON u.id = s.user_id "
                "WHERE s.token_hash = %s AND s.expires_at > now()",
                (token_hash,),
            ).fetchone()
        return None if row is None else User(id=row[0], email=row[1])

    def delete_session(self, token_hash: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = %s", (token_hash,))

    def delete_sessions(self, user_id: int, *, keep: str | None = None) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM sessions WHERE user_id = %s AND token_hash IS DISTINCT FROM %s",
                (user_id, keep),
            )

    def set_password(self, user_id: int, password_hash: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE users SET password_hash = %s WHERE id = %s", (password_hash, user_id)
            )

    def delete_user(self, user_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM users WHERE id = %s", (user_id,))
