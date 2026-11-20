"""ingest-text through the real CLI entry point: recorded SEC responses (no network), an
in-memory chunk store and a fake embedder (no database, no model download)."""

import json
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pytest

from filingcheck.__main__ import main
from filingcheck.adapters.sec.endpoints import (
    COMPANY_TICKERS_URL,
    companyfacts_url,
    submissions_url,
)
from filingcheck.domain.retrieval import Chunk
from tests.fakes import RecordingFetcher

FIX = Path(__file__).parents[1] / "fixtures" / "sec"
DOC = "https://www.sec.gov/Archives/edgar/data/320193/000032019326000020/aapl-20260627.htm"
SUBMISSIONS = {
    "filings": {
        "recent": {
            "accessionNumber": ["0000320193-26-000020"],
            "form": ["10-Q"],
            "filingDate": ["2026-07-31"],
            "reportDate": ["2026-06-27"],
            "primaryDocument": ["aapl-20260627.htm"],
        },
        "files": [],
    }
}
HTML = "<div>Item 1A. Risk Factors</div><p>Suppliers in Asia matter.</p>"


class _Store:
    def __init__(self) -> None:
        self.chunks: list[Chunk] = []

    def add(
        self, chunks: Sequence[Chunk], vectors: Sequence[Sequence[float]], *, chunker_version: str
    ) -> None:
        self.chunks += chunks

    def has_filing(self, accession: str, *, chunker_version: str) -> bool:
        return any(c.metadata.accession == accession for c in self.chunks)


class _Embedder:
    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [[1.0] for _ in texts]


def test_ingest_text_indexes_then_skips_on_rerun(capsys: pytest.CaptureFixture[str]) -> None:
    fetcher = RecordingFetcher(
        {
            COMPANY_TICKERS_URL: json.loads((FIX / "company_tickers.json").read_text()),
            companyfacts_url("320193"): json.loads((FIX / "aapl_companyfacts.json").read_text()),
            submissions_url("320193"): SUBMISSIONS,
        },
        texts={DOC: HTML},
    )
    store = _Store()
    argv = ["ingest-text", "--tickers", "AAPL", "--since", "2026-01-01"]
    assert main(argv, fetcher=fetcher, chunks=store, embedder=_Embedder()) == 0
    (row,) = json.loads(capsys.readouterr().out)
    assert (row["ticker"], row["filings"], row["chunks"], row["error"]) == ("AAPL", 1, 1, None)
    (c,) = store.chunks
    assert (c.metadata.fiscal_year, c.metadata.fiscal_period.value) == (2026, "Q3")
    assert c.metadata.filed == date(2026, 7, 31)

    assert main(argv, fetcher=fetcher, chunks=store, embedder=_Embedder()) == 0
    (row,) = json.loads(capsys.readouterr().out)
    assert (row["filings"], row["skipped"]) == (0, 1)


def test_filing_with_no_chunks_fails_the_run(capsys: pytest.CaptureFixture[str]) -> None:
    fetcher = RecordingFetcher(
        {
            COMPANY_TICKERS_URL: json.loads((FIX / "company_tickers.json").read_text()),
            companyfacts_url("320193"): json.loads((FIX / "aapl_companyfacts.json").read_text()),
            submissions_url("320193"): SUBMISSIONS,
        },
        texts={DOC: "<html><body></body></html>"},  # nothing to chunk
    )
    store = _Store()
    argv = ["ingest-text", "--tickers", "AAPL", "--since", "2026-01-01"]
    assert main(argv, fetcher=fetcher, chunks=store, embedder=_Embedder()) == 1
    (row,) = json.loads(capsys.readouterr().out)
    assert (row["filings"], row["chunks"]) == (0, 0)
    assert row["failed"] == ["0000320193-26-000020: no text chunks extracted"]
    assert store.chunks == []
