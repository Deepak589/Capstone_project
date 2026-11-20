from collections.abc import Sequence
from datetime import date

from filingcheck.application.ingest_text import ingest_text
from filingcheck.domain.models import Company, FiscalPeriod
from filingcheck.domain.retrieval import Chunk, Filing
from filingcheck.retrieval.chunking.section_chunker import CHUNKER_VERSION
from tests.fakes import RecordingFetcher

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


class _Store:
    def __init__(self, existing: set[str] = frozenset()) -> None:  # type: ignore[assignment]
        self.existing = set(existing)
        self.added: list[tuple[list[Chunk], int]] = []

    def add(
        self, chunks: Sequence[Chunk], vectors: Sequence[Sequence[float]], *, chunker_version: str
    ) -> None:
        assert chunker_version == CHUNKER_VERSION and len(chunks) == len(vectors)
        self.added.append((list(chunks), len(vectors)))

    def has_filing(self, accession: str, *, chunker_version: str) -> bool:
        return accession in self.existing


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
