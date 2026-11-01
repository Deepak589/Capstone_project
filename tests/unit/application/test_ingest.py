from datetime import date
from decimal import Decimal
from pathlib import Path

from filingcheck.application.ingest import ingest, load_tickers
from filingcheck.domain.errors import ExternalServiceError
from filingcheck.domain.models import Company, Fact, FiscalPeriod, Metric, Period
from tests.fakes import InMemoryFactRepository


def _fact(cik: str) -> Fact:
    return Fact(
        cik=cik,
        metric=Metric.REVENUE,
        period=Period(fiscal_year=2024, fiscal_period=FiscalPeriod.FY, end=date(2024, 9, 28)),
        value=Decimal("1"),
        unit="USD",
        form="10-K",
        accession="0000000000-24-000001",
        filed=date(2024, 11, 1),
        source_concept="Revenues",
    )


class FakeResolver:
    def __init__(self) -> None:
        self._cos = {"AAPL": Company(cik="320193", ticker="AAPL", name="Apple Inc.")}
        self._cos["BAD"] = Company(cik="999", ticker="BAD", name="Broken Co")

    def resolve(self, query: str) -> Company | None:
        return self._cos.get(query)


class FakeSource:
    def get_facts(self, cik: str, metric: Metric | None = None) -> list[Fact]:
        if cik == "0000000999":
            raise ExternalServiceError("down", service="sec", retryable=True)
        return [_fact(cik)]


def test_ingest_stores_facts_and_reports_each_ticker() -> None:
    repo = InMemoryFactRepository()
    results = ingest(["AAPL"], FakeResolver(), FakeSource(), repo)
    assert [(r.ticker, r.facts, r.error) for r in results] == [("AAPL", 1, None)]
    assert len(repo.get_facts("0000320193")) == 1


def test_dry_run_stores_nothing() -> None:
    repo = InMemoryFactRepository()
    (r,) = ingest(["AAPL"], FakeResolver(), FakeSource(), None)
    assert r.facts == 1
    assert repo.get_facts("0000320193") == []


def test_one_failing_company_does_not_stop_the_others() -> None:
    repo = InMemoryFactRepository()
    results = ingest(["NOPE", "BAD", "AAPL"], FakeResolver(), FakeSource(), repo)
    by = {r.ticker: r for r in results}
    assert by["NOPE"].error == "unknown ticker"
    assert by["BAD"].error is not None and "down" in by["BAD"].error
    assert by["AAPL"].facts == 1


def test_load_tickers_skips_comments_and_blanks_and_dedupes(tmp_path: Path) -> None:
    f = tmp_path / "c.txt"
    f.write_text("# tech\naapl\n\nMSFT  # comment\nAAPL\n")
    assert load_tickers(f) == ["AAPL", "MSFT"]
