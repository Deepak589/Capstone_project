"""Adapter: `FactSource` backed by SEC XBRL companyfacts."""

from __future__ import annotations

from filingcheck.adapters.sec.endpoints import companyfacts_url
from filingcheck.adapters.sec.xbrl import normalize_companyfacts
from filingcheck.domain.models import Fact, Metric
from filingcheck.domain.ports import JsonFetcher


class SecFactSource:
    def __init__(self, fetcher: JsonFetcher) -> None:
        self._fetcher = fetcher

    def get_facts(self, cik: str, metric: Metric | None = None) -> list[Fact]:
        raw = self._fetcher.get_json(companyfacts_url(cik))  # raises on a bad CIK, before any fetch
        return [f for f in normalize_companyfacts(raw) if metric is None or f.metric is metric]
