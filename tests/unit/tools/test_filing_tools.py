from datetime import date
from decimal import Decimal

import pytest

from filingcheck.domain.models import Company, Fact, FiscalPeriod, Metric, Period
from filingcheck.domain.retrieval import (
    Chunk,
    ChunkMetadata,
    FilingRecord,
    RetrievalFilter,
    RetrievedChunk,
    Section,
)
from filingcheck.tools.filing_tools import FilingTools, ToolInputError
from tests.fakes import InMemoryFactRepository

APPLE = Company(cik="320193", ticker="AAPL", name="Apple Inc.")
AS_OF = date(2026, 11, 3)


def _chunk(index: int, *, filed: date = date(2025, 10, 31), accession: str = "acc") -> Chunk:
    meta = ChunkMetadata(
        cik=APPLE.cik,
        ticker="AAPL",
        form="10-K",
        accession=accession,
        filed=filed,
        fiscal_year=2025,
        fiscal_period=FiscalPeriod.FY,
        period_end=date(2025, 9, 27),
        section=Section.RISK_FACTORS,
        section_title="Item 1A. Risk Factors",
        chunk_index=index,
    )
    return Chunk(id=f"{accession}:v1:{index}", text=f"text {index}", metadata=meta)


class _Resolver:
    def resolve(self, query: str) -> Company | None:
        return APPLE if query.upper() in ("AAPL", "APPLE") else None


class _Retriever:
    def __init__(self) -> None:
        self.calls: list[tuple[str, RetrievalFilter, int]] = []

    def search(self, query: str, filt: RetrievalFilter, k: int = 8) -> list[RetrievedChunk]:
        self.calls.append((query, filt, k))
        return [RetrievedChunk(chunk=_chunk(3), score=0.9)]


class _Chunks:
    def __init__(self, chunks: list[Chunk]) -> None:
        self.chunks = {c.id: c for c in chunks}

    def get_window(self, chunk_id: str, *, before: int, after: int) -> list[Chunk]:
        c = self.chunks.get(chunk_id)
        if c is None:
            return []
        lo, hi = c.metadata.chunk_index - before, c.metadata.chunk_index + after
        same = [x for x in self.chunks.values() if x.metadata.accession == c.metadata.accession]
        window = [x for x in same if lo <= x.metadata.chunk_index <= hi]
        return sorted(window, key=lambda x: x.metadata.chunk_index)


K2025 = FilingRecord(
    accession="0000320193-25-000079", cik=APPLE.cik, ticker="AAPL", form="10-K",
    filed=date(2025, 10, 31), fiscal_year=2025, fiscal_period=FiscalPeriod.FY,
    period_end=date(2025, 9, 27), chunker_version="v1",
)  # fmt: skip


class _Filings:
    def __init__(self, records: list[FilingRecord]) -> None:
        self.records = records
        self.calls: list[tuple[str, tuple[int, ...], date | None]] = []

    def latest_filing(self, cik: str, *, as_of: date | None = None) -> FilingRecord | None:
        raise AssertionError("not used by the tools")

    def filings(
        self, cik: str, *, fiscal_years: tuple[int, ...], as_of: date | None = None
    ) -> list[FilingRecord]:
        self.calls.append((cik, fiscal_years, as_of))
        return [r for r in self.records if r.cik == cik and r.fiscal_year in fiscal_years]


def _tools(chunks: list[Chunk] | None = None) -> tuple[FilingTools, _Retriever]:
    retriever = _Retriever()
    repo = InMemoryFactRepository()
    repo.upsert(
        [
            Fact(
                cik=APPLE.cik,
                metric=Metric.REVENUE,
                period=Period(
                    fiscal_year=2025, fiscal_period=FiscalPeriod.FY, end=date(2025, 9, 27)
                ),
                value=Decimal("416161000000"),
                unit="USD",
                form="10-K",
                accession="acc-k",
                filed=date(2025, 10, 31),
                source_concept="RevenueFromContractWithCustomerExcludingAssessedTax",
            )
        ]
    )
    tools = FilingTools(
        _Resolver(), retriever, _Chunks(chunks or []), repo, filings=_Filings([K2025]), as_of=AS_OF
    )
    return tools, retriever


def test_filing_search_applies_company_period_and_as_of_filters() -> None:
    tools, retriever = _tools()
    (hit,) = tools.filing_search("Apple", "supplier risk", [2025], fiscal_period="FY",
                                 sections=["risk_factors"])  # fmt: skip
    assert (hit.chunk_id, hit.text, hit.section_title) == (
        "acc:v1:3",
        "text 3",
        "Item 1A. Risk Factors",
    )
    ((query, filt, k),) = retriever.calls
    assert query == "supplier risk" and k == 6
    assert filt == RetrievalFilter(
        ciks=("0000320193",),
        forms=("10-K", "10-Q"),
        fiscal_years=(2025,),
        fiscal_periods=(FiscalPeriod.FY,),
        as_of=AS_OF,
        prefer_sections=(Section.RISK_FACTORS,),
        prefer_fiscal_year=2025,
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"ticker": "NOPE"},  # unresolved company: never search across companies
        {"fiscal_years": []},
        {"fiscal_years": [2021, 2022, 2023, 2024]},  # caps how much one call can pull
        {"fiscal_period": "H1"},
        {"sections": ["gossip"]},
        {"k": 50},
    ],
)
def test_filing_search_rejects_bad_input(kwargs: dict[str, object]) -> None:
    tools, retriever = _tools()
    args: dict[str, object] = {"ticker": "AAPL", "query": "q", "fiscal_years": [2025]} | kwargs
    with pytest.raises(ToolInputError):
        tools.filing_search(**args)  # type: ignore[arg-type]
    assert retriever.calls == []


def test_section_reader_returns_neighbours_in_order() -> None:
    tools, _ = _tools([_chunk(i) for i in range(6)])
    hits = tools.section_reader("acc:v1:3", before=1, after=2)
    assert [h.chunk_id for h in hits] == ["acc:v1:2", "acc:v1:3", "acc:v1:4", "acc:v1:5"]


def test_section_reader_hides_filings_after_as_of_and_caps_window() -> None:
    late = [_chunk(i, filed=date(2026, 12, 1), accession="late") for i in range(3)]
    tools, _ = _tools(late)
    with pytest.raises(ToolInputError):
        tools.section_reader("late:v1:1")
    with pytest.raises(ToolInputError):
        tools.section_reader("missing:v1:0")
    with pytest.raises(ToolInputError):
        tools.section_reader("late:v1:1", before=10)


def test_xbrl_lookup_returns_the_fact_with_its_source() -> None:
    tools, _ = _tools()
    r = tools.xbrl_lookup("AAPL", "revenue", 2025, "FY")
    assert r.found and r.value == Decimal("416161000000") and r.accession == "acc-k"
    assert r.concept == "RevenueFromContractWithCustomerExcludingAssessedTax"
    assert not tools.xbrl_lookup("AAPL", "revenue", 2026, "FY").found
    with pytest.raises(ToolInputError):
        tools.xbrl_lookup("AAPL", "ebitda", 2025, "FY")


# filing_metadata -----------------------------------------------------------------------


def test_filing_metadata_returns_citable_rows_from_the_filings_table() -> None:
    tools, _ = _tools()
    (row,) = tools.filing_metadata("Apple", [2025, 2024])
    assert (row.chunk_id, row.accession, row.section) == (
        "filing:0000320193-25-000079", "0000320193-25-000079", "filing_metadata",
    )  # fmt: skip
    assert (row.form, row.fiscal_year, row.fiscal_period) == ("10-K", 2025, "FY")
    assert (row.period_end, row.filed) == (date(2025, 9, 27), date(2025, 10, 31))
    # the text is what the agent quotes; the guard checks the quote against it
    assert row.text == (
        "AAPL filed its 10-K for fiscal year 2025 (fiscal period FY, period ended 2025-09-27) "
        "with the SEC on 2025-10-31, accession 0000320193-25-000079."
    )
    assert tools._filings.calls == [(APPLE.cik, (2025, 2024), AS_OF)]  # type: ignore[attr-defined]


def test_filing_metadata_rejects_bad_input() -> None:
    tools, _ = _tools()
    with pytest.raises(ToolInputError, match="1 to 3 fiscal years"):
        tools.filing_metadata("AAPL", [2022, 2023, 2024, 2025])
    with pytest.raises(ToolInputError, match="unknown company"):
        tools.filing_metadata("NOPE", [2025])
