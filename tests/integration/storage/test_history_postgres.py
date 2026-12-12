"""PostgresHistoryStore against the real Postgres (filingcheck_test database)."""

from collections.abc import Iterator
from datetime import date

import psycopg
import pytest

from filingcheck.adapters.storage.history import PostgresHistoryStore
from filingcheck.adapters.storage.users import PostgresUserStore
from filingcheck.domain.ports import HistoryStore


@pytest.fixture
def stores(dsn: str) -> Iterator[tuple[PostgresUserStore, PostgresHistoryStore]]:
    users, history = PostgresUserStore(dsn), PostgresHistoryStore(dsn)
    users.create_schema()
    history.create_schema()
    with psycopg.connect(dsn) as conn:
        conn.execute("TRUNCATE users CASCADE")
    yield users, history


def _add(h: PostgresHistoryStore, user_id: int, kind: str = "check", cost: float = 0.01) -> int:
    return h.add(
        user_id, kind, title="Apple reported", summary="1 claim: 1 supported",  # type: ignore[arg-type]
        request={"draft": "Apple reported..."}, result={"claims": [{"label": "supported"}]},
        cost_usd=cost,
    )  # fmt: skip


def test_add_list_get_newest_first_and_per_user(
    stores: tuple[PostgresUserStore, PostgresHistoryStore],
) -> None:
    users, h = stores
    assert isinstance(h, HistoryStore)
    ana, bo = users.create_user("ana@x.io", "h"), users.create_user("bo@x.io", "h")
    first, second = _add(h, ana.id), _add(h, ana.id, "ask")
    _add(h, bo.id)
    items = h.recent(ana.id, limit=10)
    assert [i.id for i in items] == [second, first] and items[0].kind == "ask"
    entry = h.get(ana.id, first)
    assert entry is not None and entry.request == {"draft": "Apple reported..."}
    assert entry.result["claims"][0]["label"] == "supported"
    assert h.get(bo.id, first) is None  # another user's entry is invisible
    assert len(h.recent(ana.id, limit=1)) == 1


def test_delete_and_clear_only_touch_own_entries(
    stores: tuple[PostgresUserStore, PostgresHistoryStore],
) -> None:
    users, h = stores
    ana, bo = users.create_user("ana@x.io", "h"), users.create_user("bo@x.io", "h")
    mine, theirs = _add(h, ana.id), _add(h, bo.id)
    assert not h.delete(ana.id, theirs)
    assert h.delete(ana.id, mine) and not h.delete(ana.id, mine)
    _add(h, ana.id), _add(h, ana.id)
    assert h.clear(ana.id) == 2 and h.recent(ana.id, limit=10) == []
    assert len(h.recent(bo.id, limit=10)) == 1


def test_usage_counts_since_a_date(stores: tuple[PostgresUserStore, PostgresHistoryStore]) -> None:
    users, h = stores
    ana = users.create_user("ana@x.io", "h")
    _add(h, ana.id, cost=0.01), _add(h, ana.id, cost=0.02), _add(h, ana.id, "ask", cost=0.005)
    u = h.usage(ana.id, since=date(2000, 1, 1))
    assert (u.checks, u.questions) == (2, 1) and u.cost_usd == pytest.approx(0.035)
    later = h.usage(ana.id, since=date(2999, 1, 1))
    assert (later.checks, later.questions, later.cost_usd) == (0, 0, 0)


def test_deleting_the_user_deletes_history(
    stores: tuple[PostgresUserStore, PostgresHistoryStore],
) -> None:
    users, h = stores
    ana = users.create_user("ana@x.io", "h")
    _add(h, ana.id)
    users.delete_user(ana.id)
    assert h.recent(ana.id, limit=10) == []
