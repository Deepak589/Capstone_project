"""build-goldset and eval-retrieval through the real CLI: recorded SEC ticker map, fake LLM,
fake passage sampler and retriever (no network, no paid API, no model)."""

import csv
import json
from pathlib import Path

import pytest

from filingcheck.__main__ import main
from filingcheck.adapters.sec.endpoints import COMPANY_TICKERS_URL
from filingcheck.domain.retrieval import RetrievalFilter, RetrievedChunk
from tests.fakes import InMemoryFactRepository, QueuedLLM, RecordingFetcher
from tests.unit.application.test_build_goldset import _chunk, _gen
from tests.unit.application.test_build_test_set import FACTS

FIX = Path(__file__).parents[1] / "fixtures" / "sec"


@pytest.fixture
def fetcher() -> RecordingFetcher:
    return RecordingFetcher(
        {COMPANY_TICKERS_URL: json.loads((FIX / "company_tickers.json").read_text())}
    )


class _Store:
    def __init__(self) -> None:
        self.args: dict[str, object] = {}

    def sample_passages(self, ciks, **kw):  # type: ignore[no-untyped-def]
        self.args = {"ciks": list(ciks), **kw}
        return [_chunk()]

    def search(self, query: str, filt: RetrievalFilter, k: int = 8) -> list[RetrievedChunk]:
        return [RetrievedChunk(chunk=_chunk(), score=1.0)]

    def has_span(self, accession: str, cik: str, span: str) -> bool:
        c = _chunk()
        return (accession, cik) == (c.metadata.accession, c.metadata.cik) and span in c.text


def test_build_goldset_then_eval_retrieval(
    tmp_path: Path, fetcher: RecordingFetcher, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "gold.jsonl"
    store = _Store()
    argv = ["build-goldset", "--tickers", "AAPL", "--per-company", "3", "--as-of", "2026-11-03",
            "--out", str(out)]  # fmt: skip
    assert main(argv, fetcher=fetcher, llm=QueuedLLM([_gen()]), chunks=store) == 0
    assert store.args["ciks"] == ["0000320193"] and store.args["per_company"] == 3

    rows = [json.loads(line) for line in out.read_text().splitlines()]
    assert [r["label"] for r in rows] == ["supported", "refuted"]
    manifest = json.loads(out.with_suffix(".manifest.json").read_text())
    assert manifest["n_passages"] == 1 and manifest["n_claims"] == 2 and manifest["as_of"]
    with out.with_suffix(".handcheck.csv").open() as f:
        check = list(csv.DictReader(f))
    assert len(check) == 2 and check[0]["label_correct"] == "" and check[0]["evidence_quote"]

    # frozen: never overwritten
    with pytest.raises(SystemExit):
        main(argv, fetcher=fetcher, llm=QueuedLLM([_gen()]), chunks=store)
    capsys.readouterr()

    results = tmp_path / "results"
    argv = ["eval-retrieval", "--goldset", str(out), "--as-of", "2026-11-03",
            "--results-dir", str(results), "--k", "5", "--no-hyde"]  # fmt: skip
    assert main(argv, fetcher=fetcher, retriever=store) == 0
    (path,) = results.iterdir()
    res = json.loads(path.read_text())
    assert res["product"]["recall_at"]["5"] == 1.0 and res["plain"]["n"] == 2
    assert res["config"]["goldset_sha256"] and res["config"]["as_of"] == "2026-11-03"


def test_eval_retrieval_with_hyde_records_it(tmp_path: Path, fetcher: RecordingFetcher) -> None:
    out = tmp_path / "gold.jsonl"
    store = _Store()
    argv = ["build-goldset", "--tickers", "AAPL", "--per-company", "3", "--as-of", "2026-11-03",
            "--out", str(out)]  # fmt: skip
    assert main(argv, fetcher=fetcher, llm=QueuedLLM([_gen()]), chunks=store) == 0

    results = tmp_path / "results"
    llm = QueuedLLM(["passage"] * 4)  # one HyDE call per search: 2 claims x 2 modes
    argv = ["eval-retrieval", "--goldset", str(out), "--as-of", "2026-11-03",
            "--results-dir", str(results)]  # fmt: skip
    assert main(argv, fetcher=fetcher, retriever=store, llm=llm) == 0
    (path,) = results.iterdir()
    assert path.name.endswith("_retrieval_hyde.json")
    res = json.loads(path.read_text())
    assert res["config"]["hyde"] is True and len(llm.calls) == 4


def _repo() -> InMemoryFactRepository:
    repo = InMemoryFactRepository()
    repo.upsert(FACTS)
    return repo


def test_build_goldset_with_numeric_rows_validates_and_reports_balance(
    tmp_path: Path, fetcher: RecordingFetcher, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "gold.jsonl"
    companies = tmp_path / "companies.txt"
    companies.write_text("# tech\nAAPL\n")
    argv = ["build-goldset", "--tickers", "AAPL", "--per-company", "1", "--as-of", "2026-11-03",
            "--companies-file", str(companies), "--with-numeric", "--out", str(out)]  # fmt: skip
    assert main(argv, fetcher=fetcher, llm=QueuedLLM([_gen()]), chunks=_Store(), repo=_repo()) == 0

    rows = [json.loads(line) for line in out.read_text().splitlines()]
    assert {r["claim"]["claim_type"] for r in rows} == {"qualitative", "numeric"}
    assert all(r["claim"]["period"]["end"] and r["evidence"] for r in rows)
    with out.with_suffix(".handcheck.csv").open() as f:
        check = list(csv.DictReader(f))
    xbrl = [r for r in check if r["form_section"] == "xbrl"]
    assert xbrl and all("Revenues" in r["evidence_quote"] for r in xbrl)
    assert all(r["label_correct"] == "" for r in check)
    manifest = json.loads(out.with_suffix(".manifest.json").read_text())
    assert manifest["status"] == "unsigned golden candidate set"
    assert manifest["validation_problems"] == []
    assert manifest["balance"]["AAPL|tech|qualitative|supported"] == 1
    assert sum(manifest["balance"].values()) == len(rows)


def test_build_goldset_writes_nothing_when_a_row_fails_validation(
    tmp_path: Path, fetcher: RecordingFetcher, capsys: pytest.CaptureFixture[str]
) -> None:
    class _NoSpans(_Store):
        def has_span(self, accession: str, cik: str, span: str) -> bool:
            return False

    out = tmp_path / "gold.jsonl"
    argv = ["build-goldset", "--tickers", "AAPL", "--per-company", "1", "--as-of", "2026-11-03",
            "--out", str(out)]  # fmt: skip
    assert main(argv, fetcher=fetcher, llm=QueuedLLM([_gen()]), chunks=_NoSpans()) == 1
    assert list(tmp_path.iterdir()) == []
    assert "span not in filing" in capsys.readouterr().err


def test_build_goldset_skips_passages_already_in_an_excluded_set(
    tmp_path: Path, fetcher: RecordingFetcher
) -> None:
    first = tmp_path / "pilot.jsonl"
    argv = ["build-goldset", "--tickers", "AAPL", "--per-company", "1", "--as-of", "2026-11-03",
            "--out", str(first)]  # fmt: skip
    assert main(argv, fetcher=fetcher, llm=QueuedLLM([_gen()]), chunks=_Store()) == 0
    out = tmp_path / "gold.jsonl"
    llm = QueuedLLM([_gen()])
    argv = ["build-goldset", "--tickers", "AAPL", "--per-company", "1", "--as-of", "2026-11-03",
            "--exclude", str(first), "--out", str(out)]  # fmt: skip
    assert main(argv, fetcher=fetcher, llm=llm, chunks=_Store()) == 0
    assert llm.calls == [] and out.read_text() == ""
    assert json.loads(out.with_suffix(".manifest.json").read_text())["n_excluded_passages"] == 1
