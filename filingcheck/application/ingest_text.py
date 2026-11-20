"""Index filing text: list filings -> download -> sections -> chunks -> embed -> store.

Append-only and idempotent: a filing already stored for this chunker version is not even
downloaded. One failing filing or ticker never stops the rest; failures are reported.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

from filingcheck.adapters.sec.filing_text import html_to_blocks, split_sections
from filingcheck.domain.errors import ExternalServiceError
from filingcheck.domain.ports import (
    ChunkRepository,
    CompanyResolver,
    Embedder,
    FilingSource,
    TextFetcher,
)
from filingcheck.retrieval.chunking.section_chunker import (
    CHUNKER_VERSION,
    chunk_filing,
    embedding_text,
)


@dataclass
class TextIngestResult:
    ticker: str
    filings: int = 0  # downloaded and chunked this run
    skipped: int = 0  # already stored
    chunks: int = 0
    failed: list[str] = field(default_factory=list)  # "accession: reason"
    error: str | None = None


def ingest_text(
    tickers: Sequence[str],
    resolver: CompanyResolver,
    filings: FilingSource,
    docs: TextFetcher,
    store: ChunkRepository,
    embedder: Embedder,
    *,
    since: date,
) -> list[TextIngestResult]:
    results: list[TextIngestResult] = []
    for ticker in tickers:
        res = TextIngestResult(ticker)
        results.append(res)
        company = resolver.resolve(ticker)
        if company is None:
            res.error = "unknown ticker"
            continue
        try:
            listed = filings.list_filings(company.cik, since=since, ticker=company.ticker)
        except ExternalServiceError as e:
            res.error = str(e)
            continue
        for filing in listed:
            if store.has_filing(filing.accession, chunker_version=CHUNKER_VERSION):
                res.skipped += 1
                continue
            try:
                html = docs.get_text(filing.url)
                chunks = chunk_filing(filing, split_sections(html_to_blocks(html)))
                if not chunks:  # never a silent success: nothing would be searchable
                    res.failed.append(f"{filing.accession}: no text chunks extracted")
                    continue
                vectors = embedder.embed([embedding_text(c) for c in chunks])
                store.add(chunks, vectors, chunker_version=CHUNKER_VERSION)
            except ExternalServiceError as e:
                res.failed.append(f"{filing.accession}: {e}")
                continue
            res.filings += 1
            res.chunks += len(chunks)
    return results
