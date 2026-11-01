"""Fetch facts for a list of tickers and store them. One company failing never stops the rest."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from filingcheck.domain.errors import ExternalServiceError
from filingcheck.domain.ports import CompanyResolver, FactRepository, FactSource


@dataclass(frozen=True)
class IngestResult:
    ticker: str
    cik: str | None
    facts: int
    error: str | None = None


def load_tickers(path: Path) -> list[str]:
    """One ticker per line; `#` starts a comment. Upper-cased, duplicates dropped, order kept."""
    seen: dict[str, None] = {}
    for line in path.read_text().splitlines():
        t = line.split("#", 1)[0].strip().upper()
        if t:
            seen[t] = None
    return list(seen)


def ingest(
    tickers: Sequence[str],
    resolver: CompanyResolver,
    source: FactSource,
    repo: FactRepository | None,
) -> list[IngestResult]:
    """`repo=None` is a dry run: facts are fetched and counted, nothing is stored."""
    results: list[IngestResult] = []
    for ticker in tickers:
        company = resolver.resolve(ticker)
        if company is None:
            results.append(IngestResult(ticker, None, 0, "unknown ticker"))
            continue
        try:
            facts = source.get_facts(company.cik)
            if repo is not None:
                repo.upsert(facts)
        except ExternalServiceError as e:
            results.append(IngestResult(ticker, company.cik, 0, str(e)))
            continue
        results.append(IngestResult(ticker, company.cik, len(facts)))
    return results
