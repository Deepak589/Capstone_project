from collections.abc import Sequence
from datetime import date

from filingcheck.adapters.sec.filing_text import html_to_blocks, split_sections
from filingcheck.application.ingest_text import ingest_text, parse_hash
from filingcheck.domain.errors import ExternalServiceError
from filingcheck.domain.models import Company, FiscalPeriod
from filingcheck.domain.retrieval import Filing
from filingcheck.retrieval.chunking.section_chunker import CHUNKER_VERSION, chunk_filing
from tests.fakes import InMemoryChunkStore, RecordingFetcher

APPLE = Company(cik="0000320193", ticker="AAPL", name="Apple Inc.")
HTML = """<div>Item 1A. Risk Factors</div><p>Suppliers in Asia matter.</p>
<div>Item 7. Management's Discussion and Analysis</div><p>Net sales grew.</p>"""


def _filing(accn: str, url: str) -> Filing:
    return Filing(
        cik=APPLE.cik,
        ticker="AAPL",
        form="10-K",
        accession=accn,
        filed=date(2025, 10, 31),
        fiscal_year=2025,
        fiscal_period=FiscalPeriod.FY,
        period_end=date(2025, 9, 27),
        url=url,
    )


class _Filings:
    def __init__(self, filings: list[Filing]) -> None:
        self.filings = filings
        self.since: date | None = None

    def list_filings(self, cik: str, *, since: date, ticker: str | None = None) -> list[Filing]:
        self.since = since
        return self.filings


class _Resolver:
    def resolve(self, query: str) -> Company | None:
        return APPLE if query == "AAPL" else None


_Store = InMemoryChunkStore  # shared ChunkRepository fake (filings rows since 20 Nov)


class _Embedder:
    def __init__(self) -> None:
        self.texts: list[str] = []

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.texts += texts
        return [[0.0] for _ in texts]


def test_ingests_new_filings_skips_stored_ones_and_reports_failures() -> None:
    new, old, broken = (
        _filing("new", "https://www.sec.gov/new.htm"),
        _filing("old", "https://www.sec.gov/old.htm"),
        _filing("broken", "https://www.sec.gov/broken.htm"),
    )
    filings = _Filings([new, old, broken])
    docs = RecordingFetcher(texts={new.url: HTML, broken.url: ""})  # empty doc: no chunks
    store, embedder = _Store({"old"}), _Embedder()

    (res,) = ingest_text(
        ["AAPL"], _Resolver(), filings, docs, store, embedder, since=date(2023, 1, 1)
    )
    assert (res.ticker, res.filings, res.skipped, res.error) == ("AAPL", 1, 1, None)
    assert res.chunks == 2
    # a filing that yields no chunks is a failure, not a silent success (INTC/GE, 19 Nov)
    assert res.failed == ["broken: no text chunks extracted"]
    assert filings.since == date(2023, 1, 1)
    assert old.url not in docs.urls  # already stored: not even downloaded
    ((chunks, _),) = store.added
    assert [c.metadata.accession for c in chunks] == ["new", "new"]
    # embedding text carries context the verbatim chunk text lacks
    assert embedder.texts[0].startswith("AAPL 10-K fiscal 2025 FY | Item 1A. Risk Factors\n")
    assert embedder.texts[0].endswith("Suppliers in Asia matter.")


def test_one_failing_filing_or_ticker_never_stops_the_rest() -> None:
    bad, good = (
        _filing("bad", "https://www.sec.gov/bad.htm"),
        _filing("good", "https://www.sec.gov/good.htm"),
    )
    docs = RecordingFetcher(texts={good.url: HTML}, fail_first=1, retryable=False)
    store = _Store()
    results = ingest_text(
        ["NOPE", "AAPL"], _Resolver(), _Filings([bad, good]), docs, store, _Embedder(),
        since=date(2023, 1, 1),
    )  # fmt: skip
    assert results[0].error == "unknown ticker"
    aapl = results[1]
    assert aapl.chunks == 2 and aapl.failed == ["bad: boom"] and aapl.error is None


# --- filings table bookkeeping (20 Nov) -----------------------------------------------------

EDITED = HTML.replace("Net sales grew.", "Net sales fell.")  # one sentence changed
URL = "https://www.sec.gov/f.htm"


def _sections(html: str):  # type: ignore[no-untyped-def]
    return split_sections(html_to_blocks(html))


def _run(store: InMemoryChunkStore, cache: dict[str, str], **kw: object):  # type: ignore[no-untyped-def]
    docs = RecordingFetcher(texts=dict(cache))
    embedder = _Embedder()
    (res,) = ingest_text(
        ["AAPL"], _Resolver(), _Filings([_filing("f", URL)]), docs, store, embedder,
        since=date(2023, 1, 1), cached=cache.get, **kw,  # type: ignore[arg-type]
    )  # fmt: skip
    return res, docs, embedder


def test_parse_hash_is_deterministic_and_moves_on_a_one_sentence_edit() -> None:
    assert parse_hash(_sections(HTML)) == parse_hash(_sections(HTML))
    assert parse_hash(_sections(HTML)) != parse_hash(_sections(EDITED))
    # section assignment is part of the parser output (the INTC and Amazon bugs lived there)
    moved = HTML.replace("Item 1A. Risk Factors", "Item 1. Business")
    assert parse_hash(_sections(HTML)) != parse_hash(_sections(moved))


def test_new_filing_writes_chunks_and_a_filings_row_together() -> None:
    store = InMemoryChunkStore()
    res, _, _ = _run(store, {URL: HTML})
    assert (res.listed, res.filings, res.chunks, res.rows, res.stored_chunks) == (1, 1, 2, 1, 2)
    rec = store.records["f"]
    assert rec.chunker_version == CHUNKER_VERSION
    assert (rec.parse_hash, rec.n_chunks) == (parse_hash(_sections(HTML)), 2)
    assert rec.n_blocks == 2


def test_unchanged_filing_is_skipped_from_cache_without_download_or_embedding() -> None:
    store = InMemoryChunkStore()
    _run(store, {URL: HTML})
    res, docs, embedder = _run(store, {URL: HTML})
    assert (res.skipped, res.filings, res.stale) == (1, 0, [])
    assert docs.urls == [] and embedder.texts == []


def test_one_sentence_changed_is_stale_and_only_refresh_replaces_it() -> None:
    store = InMemoryChunkStore()
    _run(store, {URL: HTML})
    res, docs, embedder = _run(store, {URL: EDITED})
    assert res.stale == ["f: parse changed"] and res.skipped == 0
    assert embedder.texts == [] and docs.urls == []
    assert "Net sales grew." in [c.text for c in store.chunks]  # untouched without refresh

    res, _, embedder = _run(store, {URL: EDITED}, refresh=True)
    assert (res.refreshed, res.chunks, res.stale) == (1, 2, [])
    texts = [c.text for c in store.chunks]
    assert "Net sales fell." in texts and "Net sales grew." not in texts and len(texts) == 2
    assert store.records["f"].parse_hash == parse_hash(_sections(EDITED))


def test_chunk_count_mismatch_is_stale() -> None:
    store = InMemoryChunkStore()
    _run(store, {URL: HTML})
    store.hashes["f"].append("extra-row")
    res, _, _ = _run(store, {URL: HTML})
    assert res.stale == ["f: n_chunks 2 != 3 stored"]


def test_legacy_chunks_matching_the_parser_are_backfilled_without_embedding() -> None:
    store = InMemoryChunkStore()
    store.legacy(chunk_filing(_filing("f", URL), _sections(HTML)))
    res, docs, embedder = _run(store, {URL: HTML})
    assert (res.backfilled, res.skipped, res.stale, res.rows) == (1, 0, [], 1)
    assert embedder.texts == [] and docs.urls == [] and store.added == []
    assert store.records["f"].parse_hash == parse_hash(_sections(HTML))
    assert store.records["f"].n_chunks == 2


def test_legacy_chunks_from_an_older_parser_are_stale_not_stamped() -> None:
    store = InMemoryChunkStore()
    store.legacy(chunk_filing(_filing("f", URL), _sections(EDITED)))  # older parse (ORCL case)
    res, _, _ = _run(store, {URL: HTML})
    assert res.stale == ["f: stored chunks differ from current parse"]
    assert "f" not in store.records


def test_stored_filing_with_no_cached_copy_is_skipped_unchecked() -> None:
    store = InMemoryChunkStore(["f"])
    res, docs, _ = _run(store, {})
    assert (res.skipped, res.stale, res.backfilled) == (1, [], 0)
    assert docs.urls == []


def test_zero_chunk_filing_is_failed_and_recorded_as_zero() -> None:
    store = InMemoryChunkStore()
    res, _, _ = _run(store, {URL: "<html></html>"})
    assert res.failed == ["f: no text chunks extracted"]
    assert store.records["f"].n_chunks == 0 and store.chunks == []


def test_audit_never_downloads_or_embeds_but_backfills() -> None:
    store = InMemoryChunkStore()
    res, docs, embedder = _run(store, {URL: HTML}, audit=True)
    assert res.missing == ["f: no chunks stored"] and res.filings == 0
    assert docs.urls == [] and embedder.texts == []

    store.legacy(chunk_filing(_filing("f", URL), _sections(HTML)))
    res, _, _ = _run(store, {URL: EDITED}, audit=True, refresh=True)
    assert res.stale == ["f: stored chunks differ from current parse"] and res.refreshed == 0
    res, _, _ = _run(store, {URL: HTML}, audit=True)
    assert res.backfilled == 1 and "f" in store.records


def test_refresh_keeps_old_chunks_when_embedding_fails() -> None:
    class _Broken(_Embedder):
        def embed(self, texts: Sequence[str]) -> list[list[float]]:
            raise ExternalServiceError("model down", service="embedder")

    store = InMemoryChunkStore()
    _run(store, {URL: HTML})
    (res,) = ingest_text(
        ["AAPL"], _Resolver(), _Filings([_filing("f", URL)]), RecordingFetcher(), store,
        _Broken(), since=date(2023, 1, 1), cached={URL: EDITED}.get, refresh=True,
    )  # fmt: skip
    assert res.failed == ["f: model down"] and res.refreshed == 0
    assert "Net sales grew." in [c.text for c in store.chunks]


def test_refresh_never_wipes_a_filing_whose_new_parse_is_empty() -> None:
    store = InMemoryChunkStore()
    _run(store, {URL: HTML})
    res, _, _ = _run(store, {URL: "<html></html>"}, refresh=True)  # parser regression
    assert res.failed == ["f: no text chunks extracted"] and res.refreshed == 0
    assert len(store.chunks) == 2 and store.records["f"].n_chunks == 2


def test_chunk_count_mismatch_is_stale_even_without_a_cached_copy() -> None:
    store = InMemoryChunkStore()
    _run(store, {URL: HTML})
    store.hashes["f"].append("extra-row")
    res, _, _ = _run(store, {})
    assert res.stale == ["f: n_chunks 2 != 3 stored"] and res.skipped == 0


def test_audit_tells_a_zero_chunk_row_from_a_missing_one() -> None:
    store = InMemoryChunkStore()
    _run(store, {URL: "<html></html>"})  # recorded with n_chunks 0
    res, _, _ = _run(store, {URL: HTML}, audit=True)
    assert res.missing == ["f: filings row has 0 chunks"]
