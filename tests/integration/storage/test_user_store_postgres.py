"""PostgresUserStore against the real Postgres (filingcheck_test database)."""

from collections.abc import Iterator

import psycopg
import pytest

from filingcheck.adapters.storage.users import PostgresUserStore
from filingcheck.domain.errors import EmailTakenError, ExternalServiceError
from filingcheck.domain.ports import UserStore


@pytest.fixture
def store(dsn: str) -> Iterator[PostgresUserStore]:
    s = PostgresUserStore(dsn)
    s.create_schema()
    with psycopg.connect(dsn) as conn:
        conn.execute("TRUNCATE users CASCADE")
    yield s


def test_implements_the_port(store: PostgresUserStore) -> None:
    assert isinstance(store, UserStore)


def test_create_then_fetch_credentials(store: PostgresUserStore) -> None:
    user = store.create_user("ana@example.com", "scrypt$hash")
    found = store.get_credentials("ana@example.com")
    assert found == (user, "scrypt$hash")
    assert store.get_credentials("nobody@example.com") is None


def test_duplicate_email_raises_email_taken(store: PostgresUserStore) -> None:
    store.create_user("ana@example.com", "h1")
    with pytest.raises(EmailTakenError):
        store.create_user("ana@example.com", "h2")


def test_session_lookup_logout_and_expiry(store: PostgresUserStore) -> None:
    user = store.create_user("ana@example.com", "h")
    store.create_session(user.id, "live", ttl_s=3600)
    store.create_session(user.id, "old", ttl_s=-1)
    assert store.user_for_session("live") == user
    assert store.user_for_session("old") is None  # expired
    assert store.user_for_session("unknown") is None
    store.delete_session("live")
    assert store.user_for_session("live") is None


def test_database_down_is_a_domain_error() -> None:
    s = PostgresUserStore("postgresql://x:y@localhost:1/none", connect_timeout_s=1)
    with pytest.raises(ExternalServiceError):
        s.get_credentials("ana@example.com")


def test_set_password_and_delete_sessions_keeping_one(store: PostgresUserStore) -> None:
    ana = store.create_user("ana@example.com", "old")
    for t in ("t1", "t2", "t3"):
        store.create_session(ana.id, t, ttl_s=60)
    store.set_password(ana.id, "new")
    assert store.get_credentials("ana@example.com") == (ana, "new")
    store.delete_sessions(ana.id, keep="t2")
    assert [store.user_for_session(t) for t in ("t1", "t2", "t3")] == [None, ana, None]
    store.delete_sessions(ana.id)
    assert store.user_for_session("t2") is None


def test_delete_user_removes_sessions_and_frees_the_email(store: PostgresUserStore) -> None:
    ana = store.create_user("ana@example.com", "h")
    store.create_session(ana.id, "t", ttl_s=60)
    store.delete_user(ana.id)
    assert store.get_credentials("ana@example.com") is None
    assert store.user_for_session("t") is None
    store.create_user("ana@example.com", "h2")  # email can be used again
