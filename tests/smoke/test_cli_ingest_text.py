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
from tests.fakes import InMemoryChunkStore, RecordingFetcher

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


_Store = InMemoryChunkStore  # shared ChunkRepository fake (filings rows since 20 Nov)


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
    store, cached = _Store(), {DOC: HTML}.get  # never the real disk cache
    argv = ["ingest-text", "--tickers", "AAPL", "--since", "2026-01-01"]
    assert main(argv, fetcher=fetcher, chunks=store, embedder=_Embedder(), cached=cached) == 0
    (row,) = json.loads(capsys.readouterr().out)
    assert (row["ticker"], row["filings"], row["chunks"], row["error"]) == ("AAPL", 1, 1, None)
    (c,) = store.chunks
    assert (c.metadata.fiscal_year, c.metadata.fiscal_period.value) == (2026, "Q3")
    assert c.metadata.filed == date(2026, 7, 31)

    assert main(argv, fetcher=fetcher, chunks=store, embedder=_Embedder(), cached=cached) == 0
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
    assert main(argv, fetcher=fetcher, chunks=store, embedder=_Embedder(), cached={}.get) == 1
    (row,) = json.loads(capsys.readouterr().out)
    assert (row["filings"], row["chunks"]) == (0, 0)
    assert row["failed"] == ["0000320193-26-000020: no text chunks extracted"]
    assert store.chunks == []


def test_one_sentence_edit_is_stale_audited_then_refreshed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Same accession, one sentence changed in the cached document: listed as stale (exit 0,
    nothing touched), shown by --audit, replaced by --refresh."""
    html = HTML + "<p>Demand was strong.</p>"
    fetcher = RecordingFetcher(
        {
            COMPANY_TICKERS_URL: json.loads((FIX / "company_tickers.json").read_text()),
            companyfacts_url("320193"): json.loads((FIX / "aapl_companyfacts.json").read_text()),
            submissions_url("320193"): SUBMISSIONS,
        },
        texts={DOC: html},
    )
    store, cache = _Store(), {DOC: html}
    argv = ["ingest-text", "--tickers", "AAPL", "--since", "2026-01-01"]

    def run(*extra: str) -> tuple[int, dict[str, object]]:
        code = main([*argv, *extra], fetcher=fetcher, chunks=store, embedder=_Embedder(),
                     cached=cache.get)  # fmt: skip
        (row,) = json.loads(capsys.readouterr().out)
        return code, row

    assert run()[0] == 0
    cache[DOC] = html.replace("Demand was strong.", "Demand was weak.")
    code, row = run()
    assert code == 0 and row["stale"] == ["0000320193-26-000020: parse changed"]
    assert "Demand was strong." in store.chunks[0].text  # untouched

    code, row = run("--audit")
    assert code == 0 and row["stale"] == ["0000320193-26-000020: parse changed"]
    assert (row["listed"], row["rows"], row["stored_chunks"]) == (1, 1, 1)

    code, row = run("--refresh")
    assert code == 0 and (row["refreshed"], row["stale"]) == (1, [])
    (chunk,) = store.chunks
    assert "Demand was weak." in chunk.text and "strong" not in chunk.text
    assert run()[1]["skipped"] == 1


def test_audit_lists_missing_filings_without_downloading(
    capsys: pytest.CaptureFixture[str],
) -> None:
    fetcher = RecordingFetcher(
        {
            COMPANY_TICKERS_URL: json.loads((FIX / "company_tickers.json").read_text()),
            companyfacts_url("320193"): json.loads((FIX / "aapl_companyfacts.json").read_text()),
            submissions_url("320193"): SUBMISSIONS,
        },
        texts={DOC: HTML},
    )
    argv = ["ingest-text", "--audit", "--tickers", "AAPL", "--since", "2026-01-01"]
    store = _Store()
    assert main(argv, fetcher=fetcher, chunks=store, embedder=_Embedder(), cached={}.get) == 0
    (row,) = json.loads(capsys.readouterr().out)
    assert row["missing"] == ["0000320193-26-000020: no chunks stored"]
    assert DOC not in fetcher.urls and store.chunks == []
