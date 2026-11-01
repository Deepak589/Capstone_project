import json
from pathlib import Path

import pytest

from filingcheck.adapters.sec.company_resolver import SecCompanyResolver
from filingcheck.adapters.sec.endpoints import COMPANY_TICKERS_URL
from filingcheck.domain.ports import CompanyResolver
from tests.fakes import RecordingFetcher

FIXTURE = Path(__file__).parents[2] / "fixtures" / "sec" / "company_tickers.json"


@pytest.fixture
def fetcher() -> RecordingFetcher:
    return RecordingFetcher({COMPANY_TICKERS_URL: json.loads(FIXTURE.read_text())})


@pytest.fixture
def resolver(fetcher: RecordingFetcher) -> SecCompanyResolver:
    return SecCompanyResolver(fetcher)


def test_implements_port(resolver: SecCompanyResolver) -> None:
    assert isinstance(resolver, CompanyResolver)


def test_constructor_does_not_fetch(fetcher: RecordingFetcher) -> None:
    SecCompanyResolver(fetcher)
    assert fetcher.urls == []


@pytest.mark.parametrize("query", ["AAPL", "aapl", "  AAPL  "])
def test_ticker_is_case_and_space_insensitive(resolver: SecCompanyResolver, query: str) -> None:
    company = resolver.resolve(query)
    assert company is not None
    assert company.cik == "0000320193"
    assert company.ticker == "AAPL"
    assert company.name == "Apple Inc."


@pytest.mark.parametrize("query", ["BRK-B", "BRK.B", "brk.b"])
def test_dot_and_dash_tickers_match(resolver: SecCompanyResolver, query: str) -> None:
    company = resolver.resolve(query)
    assert company is not None
    assert company.cik == "0001067983"


def test_exact_name_match(resolver: SecCompanyResolver) -> None:
    company = resolver.resolve("microsoft corp")
    assert company is not None
    assert company.ticker == "MSFT"


@pytest.mark.parametrize("query", ["", "   ", "ZZZZ", "Apple"])
def test_unknown_returns_none(resolver: SecCompanyResolver, query: str) -> None:
    assert resolver.resolve(query) is None


def test_ticker_file_fetched_once(resolver: SecCompanyResolver, fetcher: RecordingFetcher) -> None:
    resolver.resolve("AAPL")
    resolver.resolve("MSFT")
    resolver.resolve("nope")
    assert fetcher.urls == [COMPANY_TICKERS_URL]
