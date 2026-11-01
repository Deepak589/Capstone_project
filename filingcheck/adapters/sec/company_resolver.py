"""Adapter: ticker / company name -> Company, using the SEC ticker file.

Implements the `CompanyResolver` port (filingcheck.domain.ports).
Tests: tests/unit/sec/test_company_resolver.py  (make them pass, don't edit them)

Data shape of https://www.sec.gov/files/company_tickers.json:
    {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}, "1": {...}, ...}
"""

from __future__ import annotations

from filingcheck.adapters.sec.endpoints import COMPANY_TICKERS_URL
from filingcheck.domain.models import Company
from filingcheck.domain.ports import JsonFetcher


class SecCompanyResolver:
    def __init__(self, fetcher: JsonFetcher) -> None:
        """Create a resolver that uses the SEC ticker file.

        Args:
            fetcher: a JsonFetcher that can fetch COMPANY_TICKERS_URL.
        """
        self._fetcher = fetcher
        self._by_ticker: dict[str, Company] | None = None
        self._by_name: dict[str, Company] | None = None

    def resolve(self, query: str) -> Company | None:
        """Return the Company for a ticker or exact company name, else None.

        Rules (each one has a test):
        - Ticker match is case-insensitive: "aapl" -> Apple.
        - "BRK.B" and "BRK-B" are the same ticker (SEC uses "-").
        - Exact company-name match is case-insensitive: "apple inc." -> Apple.
        - Leading/trailing spaces are ignored; empty query -> None.
        - Unknown -> None (never raise for "not found").
        - The ticker file is fetched at most once per resolver instance.
        """
        if self._by_ticker is None or self._by_name is None:
            self._load()
            assert self._by_ticker is not None and self._by_name is not None
        text = query.strip().lower()
        if not text:
            return None
        # SEC writes share-class tickers with "-": BRK.B and BRK-B are the same.
        return self._by_ticker.get(text.replace(".", "-")) or self._by_name.get(text)

    def _load(self) -> None:
        """Fetch the ticker file once and build both lookup dicts."""
        by_ticker: dict[str, Company] = {}
        by_name: dict[str, Company] = {}
        for entry in self._fetcher.get_json(COMPANY_TICKERS_URL).values():
            company = Company(cik=entry["cik_str"], ticker=entry["ticker"], name=entry["title"])
            by_ticker[entry["ticker"].lower()] = company
            by_name[company.name.lower()] = company
        self._by_ticker, self._by_name = by_ticker, by_name
