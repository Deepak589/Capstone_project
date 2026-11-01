"""PostgresFactRepository against the real Postgres from docker-compose / CI.

Runs in its own `filingcheck_test` database so a test run never touches ingested data.
"""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from filingcheck.adapters.sec.xbrl import normalize_companyfacts
from filingcheck.adapters.storage.postgres import PostgresFactRepository
from filingcheck.domain.errors import ExternalServiceError
from filingcheck.domain.models import Fact, Metric
from filingcheck.domain.ports import FactRepository, FactSource

FIXTURE = Path(__file__).parents[2] / "fixtures" / "sec" / "aapl_companyfacts.json"


@pytest.fixture(scope="module")
def apple() -> list[Fact]:
    return normalize_companyfacts(json.loads(FIXTURE.read_text()))


def test_implements_ports(repo: PostgresFactRepository) -> None:
    assert isinstance(repo, FactRepository)
    assert isinstance(repo, FactSource)  # stored facts can stand in for live SEC


def test_round_trip_returns_exactly_what_was_saved(
    repo: PostgresFactRepository, apple: list[Fact]
) -> None:
    repo.upsert(apple)
    got = repo.get_facts("0000320193")
    assert len(got) == len(apple)
    assert set(got) == set(apple)  # incl. Decimal values, dates, citation fields


def test_saving_twice_does_not_duplicate(repo: PostgresFactRepository, apple: list[Fact]) -> None:
    repo.upsert(apple)
    repo.upsert(apple)
    assert len(repo.get_facts("0000320193")) == len(apple)


def test_cik_is_padded_and_other_companies_are_separate(
    repo: PostgresFactRepository, apple: list[Fact]
) -> None:
    repo.upsert(apple)
    assert len(repo.get_facts("320193")) == len(apple)
    assert repo.get_facts("789019") == []


def test_metric_filter(repo: PostgresFactRepository, apple: list[Fact]) -> None:
    repo.upsert(apple)
    got = repo.get_facts("320193", Metric.NET_INCOME)
    assert got and {f.metric for f in got} == {Metric.NET_INCOME}


def _revenue_fy2024(apple: list[Fact]) -> Fact:
    return next(
        f
        for f in apple
        if f.metric is Metric.REVENUE
        and f.period.fiscal_year == 2024
        and f.period.fiscal_period.value == "FY"
    )


def test_later_filing_replaces_but_earlier_one_does_not(
    repo: PostgresFactRepository, apple: list[Fact]
) -> None:
    original = _revenue_fy2024(apple)
    amended = original.model_copy(
        update={"value": Decimal("1"), "accession": "amend", "filed": date(2030, 1, 1)}
    )
    stale = original.model_copy(
        update={"value": Decimal("2"), "accession": "stale", "filed": date(2001, 1, 1)}
    )
    repo.upsert([original])
    repo.upsert([amended])
    repo.upsert([stale])
    [kept] = [f for f in repo.get_facts("320193", Metric.REVENUE) if f.period == original.period]
    assert (kept.value, kept.accession) == (Decimal("1"), "amend")


def test_empty_save_is_a_no_op(repo: PostgresFactRepository) -> None:
    repo.upsert([])
    assert repo.get_facts("320193") == []


def test_unreachable_database_raises_domain_error() -> None:
    dead = PostgresFactRepository("postgresql://x:x@127.0.0.1:1/x", connect_timeout_s=1)
    with pytest.raises(ExternalServiceError) as err:
        dead.get_facts("320193")
    assert err.value.service == "postgres"
