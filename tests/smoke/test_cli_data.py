"""ingest and build-testset through the real CLI entry point, with a recorded fetcher
(no network) and an in-memory repository (no database)."""

import json
from pathlib import Path

import pytest

from filingcheck.__main__ import main
from filingcheck.adapters.sec.endpoints import COMPANY_TICKERS_URL, companyfacts_url
from tests.fakes import InMemoryFactRepository, RecordingFetcher

FIX = Path(__file__).parents[1] / "fixtures" / "sec"


@pytest.fixture
def fetcher() -> RecordingFetcher:
    return RecordingFetcher(
        {
            COMPANY_TICKERS_URL: json.loads((FIX / "company_tickers.json").read_text()),
            companyfacts_url("320193"): json.loads((FIX / "aapl_companyfacts.json").read_text()),
        }
    )


def test_ingest_dry_run_counts_facts_and_stores_nothing(
    fetcher: RecordingFetcher, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = InMemoryFactRepository()
    code = main(["ingest", "--tickers", "AAPL", "--dry-run"], fetcher=fetcher, repo=repo)
    assert code == 0
    (row,) = json.loads(capsys.readouterr().out)
    assert row["ticker"] == "AAPL" and row["facts"] > 0 and row["error"] is None
    assert repo.get_facts("0000320193") == []


def test_ingest_exits_1_when_a_ticker_fails(
    fetcher: RecordingFetcher, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["ingest", "--tickers", "AAPL,NOPE", "--dry-run"], fetcher=fetcher)
    assert code == 1
    rows = {r["ticker"]: r for r in json.loads(capsys.readouterr().out)}
    assert rows["NOPE"]["error"] == "unknown ticker"


def test_build_testset_writes_deterministic_jsonl(
    fetcher: RecordingFetcher, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = InMemoryFactRepository()
    assert main(["ingest", "--tickers", "AAPL"], fetcher=fetcher, repo=repo) == 0
    capsys.readouterr()

    out1, out2 = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    for out in (out1, out2):
        args = ["build-testset", "--tickers", "AAPL", "--limit", "10", "--out", str(out)]
        assert main(args, fetcher=fetcher, repo=repo) == 0
    assert out1.read_text() == out2.read_text()

    rows = [json.loads(line) for line in out1.read_text().splitlines()]
    assert {r["label"] for r in rows} == {"supported", "refuted", "not_enough_info"}
    summary = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert summary["claims"] == len(rows) and summary["seed"] == 42
