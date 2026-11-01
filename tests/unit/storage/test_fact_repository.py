"""PostgresFactRepository logic with a fake psycopg connection: no database needed.
The real round trip is covered in tests/integration/storage/."""

from datetime import date
from decimal import Decimal
from typing import Any

import psycopg
import pytest

from filingcheck.adapters.storage.postgres import PostgresFactRepository
from filingcheck.domain.errors import ConfigurationError, ExternalServiceError
from filingcheck.domain.models import Fact, FiscalPeriod, Metric, Period


class FakeCursor:
    def __init__(self, log: list[tuple[str, Any]]) -> None:
        self._log = log

    def executemany(self, sql: str, rows: list[tuple[Any, ...]]) -> None:
        self._log.append((sql, rows))


class FakeResult:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._rows


class FakeConnection:
    def __init__(self, rows: list[tuple[Any, ...]] | None = None) -> None:
        self.log: list[tuple[str, Any]] = []
        self._rows = rows or []

    def __enter__(self) -> "FakeConnection":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] | None = None) -> FakeResult:
        self.log.append((sql, params))
        return FakeResult(self._rows)

    def cursor(self) -> FakeCursor:
        return FakeCursor(self.log)


def _fact() -> Fact:
    return Fact(
        cik="0000320193",
        metric=Metric.REVENUE,
        period=Period(
            fiscal_year=2024,
            fiscal_period=FiscalPeriod.FY,
            start=date(2023, 10, 1),
            end=date(2024, 9, 28),
        ),
        value=Decimal("391035000000"),
        unit="USD",
        form="10-K",
        accession="0000320193-24-000123",
        filed=date(2024, 11, 1),
        source_concept="RevenueFromContractWithCustomerExcludingAssessedTax",
    )


def _row(f: Fact) -> tuple[Any, ...]:
    p = f.period
    return (f.cik, f.metric.value, p.fiscal_year, p.fiscal_period.value, p.start, p.end,
            f.value, f.unit, f.form, f.accession, f.filed, f.source_concept)  # fmt: skip


@pytest.fixture
def conn(monkeypatch: pytest.MonkeyPatch) -> FakeConnection:
    fake = FakeConnection()
    monkeypatch.setattr(psycopg, "connect", lambda *a, **k: fake)
    return fake


def _repo() -> PostgresFactRepository:
    return PostgresFactRepository("postgresql://unused")


def test_upsert_sends_columns_in_order_and_never_lets_an_older_filing_win(
    conn: FakeConnection,
) -> None:
    _repo().upsert([_fact()])
    [(sql, rows)] = conn.log
    assert rows == [_row(_fact())]
    assert "ON CONFLICT (cik, metric, fiscal_year, fiscal_period)" in sql
    assert "WHERE EXCLUDED.filed >= facts.filed" in sql


def test_empty_upsert_does_not_connect(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: object, **k: object) -> None:
        raise AssertionError("connected")

    monkeypatch.setattr(psycopg, "connect", boom)
    _repo().upsert([])


def test_get_facts_pads_cik_and_maps_rows_to_facts(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeConnection(rows=[_row(_fact())])
    monkeypatch.setattr(psycopg, "connect", lambda *a, **k: fake)
    assert _repo().get_facts("320193") == [_fact()]
    [(_, params)] = fake.log
    assert params == ("0000320193", None, None)


def test_get_facts_passes_the_metric_filter(conn: FakeConnection) -> None:
    _repo().get_facts("320193", Metric.NET_INCOME)
    assert conn.log[0][1] == ("0000320193", "net_income", "net_income")


def test_bad_cik_raises_before_connecting(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: object, **k: object) -> None:
        raise AssertionError("connected")

    monkeypatch.setattr(psycopg, "connect", boom)
    with pytest.raises(ConfigurationError):
        _repo().get_facts("abc")


def test_create_schema_is_idempotent_sql(conn: FakeConnection) -> None:
    _repo().create_schema()
    assert "CREATE TABLE IF NOT EXISTS facts" in conn.log[0][0]


def test_connect_failure_becomes_domain_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*a: object, **k: object) -> None:
        raise psycopg.OperationalError("down")

    monkeypatch.setattr(psycopg, "connect", fail)
    with pytest.raises(ExternalServiceError) as err:
        _repo().get_facts("320193")
    assert err.value.service == "postgres" and not isinstance(err.value, psycopg.Error)


def test_query_failure_becomes_domain_error(conn: FakeConnection) -> None:
    def fail(*a: object, **k: object) -> None:
        raise psycopg.errors.UndefinedTable("no facts table")

    conn.execute = fail  # type: ignore[method-assign,assignment]
    with pytest.raises(ExternalServiceError):
        _repo().get_facts("320193")
