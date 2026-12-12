"""The agent's read-only tools. Plain methods, unit-tested here; `filingcheck.tools.mcp_server`
exposes them over MCP.

Every tool enforces the hard rules in code, whatever the agent asks for: a resolved company
(never a cross-company search), at most 3 fiscal years per search, and `as_of` (filings and
facts filed later are invisible). Outputs are compact typed records, not raw rows.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel

from filingcheck.domain.errors import ToolInputError
from filingcheck.domain.models import Company, FiscalPeriod, Metric
from filingcheck.domain.ports import (
    ChunkReader,
    CompanyResolver,
    FactSource,
    FilingIndex,
    Retriever,
)
from filingcheck.domain.retrieval import Chunk, RetrievalFilter, Section

__all__ = ["FactResult", "FilingInfo", "FilingTools", "SearchHit", "ToolInputError"]

MAX_YEARS = 3
MAX_K = 10
MAX_WINDOW = 3


class SearchHit(BaseModel):
    chunk_id: str
    company: str
    form: str
    accession: str
    section: str
    fiscal_year: int
    fiscal_period: str
    filed: date
    section_title: str
    text: str


class FactResult(BaseModel):
    found: bool
    metric: str
    fiscal_year: int
    fiscal_period: str
    value: Decimal | None = None
    unit: str | None = None
    concept: str | None = None
    accession: str | None = None
    period_end: date | None = None
    filed: date | None = None


class FilingInfo(BaseModel):
    """One stored 10-K/10-Q's details. The agent cites it like a passage: `chunk_id` plus a
    quote from `text`, which the verdict guard checks word for word."""

    chunk_id: str
    company: str
    form: str
    accession: str
    section: str = "filing_metadata"
    fiscal_year: int
    fiscal_period: str
    period_end: date
    filed: date
    text: str


def _hit(c: Chunk) -> SearchHit:
    m = c.metadata
    return SearchHit(
        chunk_id=c.id,
        company=m.ticker or m.cik,
        form=m.form,
        accession=m.accession,
        section=m.section.value,
        fiscal_year=m.fiscal_year,
        fiscal_period=m.fiscal_period.value,
        filed=m.filed,
        section_title=m.section_title or m.section.value,
        text=c.text,
    )


def _enum(cls: type, value: str, what: str):  # type: ignore[no-untyped-def]
    try:
        return cls(value)
    except ValueError:
        allowed = ", ".join(v.value for v in cls)  # type: ignore[attr-defined]
        raise ToolInputError(f"unknown {what} {value!r}; use one of: {allowed}") from None


class FilingTools:
    def __init__(
        self,
        resolver: CompanyResolver,
        retriever: Retriever,
        chunks: ChunkReader,
        facts: FactSource,
        *,
        filings: FilingIndex,
        as_of: date | None,
    ) -> None:
        self._resolver = resolver
        self._retriever = retriever
        self._chunks = chunks
        self._facts = facts
        self._filings = filings
        self._as_of = as_of

    def _company(self, ticker: str) -> Company:
        company = self._resolver.resolve(ticker)
        if company is None:
            raise ToolInputError(f"unknown company {ticker!r}; pass a ticker such as AAPL")
        return company

    def filing_search(
        self,
        ticker: str,
        query: str,
        fiscal_years: list[int],
        fiscal_period: str | None = None,
        sections: list[str] | None = None,
        k: int = 6,
    ) -> list[SearchHit]:
        """Search one company's 10-K/10-Q text for passages about `query`."""
        if not 1 <= len(fiscal_years) <= MAX_YEARS:
            raise ToolInputError(f"give 1 to {MAX_YEARS} fiscal years")
        if not 1 <= k <= MAX_K:
            raise ToolInputError(f"k must be 1 to {MAX_K}")
        periods = (_enum(FiscalPeriod, fiscal_period, "fiscal period"),) if fiscal_period else ()
        prefer = tuple(_enum(Section, s, "section") for s in sections or ())
        company = self._company(ticker)
        filt = RetrievalFilter(
            ciks=(company.cik,),
            forms=("10-K", "10-Q"),
            fiscal_years=tuple(fiscal_years),
            fiscal_periods=periods,
            as_of=self._as_of,
            prefer_sections=prefer,
            prefer_fiscal_year=max(fiscal_years),
        )
        return [_hit(h.chunk) for h in self._retriever.search(query, filt, k)]

    def section_reader(self, chunk_id: str, before: int = 1, after: int = 1) -> list[SearchHit]:
        """Read the text around a search hit (same filing, in order)."""
        if not (0 <= before <= MAX_WINDOW and 0 <= after <= MAX_WINDOW):
            raise ToolInputError(f"before and after must be 0 to {MAX_WINDOW}")
        window = self._chunks.get_window(chunk_id, before=before, after=after)
        if not window or (self._as_of and window[0].metadata.filed > self._as_of):
            raise ToolInputError(f"unknown chunk_id {chunk_id!r}; use one from filing_search")
        return [_hit(c) for c in window]

    def xbrl_lookup(
        self, ticker: str, metric: str, fiscal_year: int, fiscal_period: str
    ) -> FactResult:
        """The reported XBRL value of a standard metric for one fiscal period."""
        m = _enum(Metric, metric, "metric")
        fp = _enum(FiscalPeriod, fiscal_period, "fiscal period")
        company = self._company(ticker)
        for f in self._facts.get_facts(company.cik, m):
            if (f.period.fiscal_year, f.period.fiscal_period) == (fiscal_year, fp) and (
                self._as_of is None or f.filed <= self._as_of
            ):
                return FactResult(
                    found=True, metric=m.value, fiscal_year=fiscal_year, fiscal_period=fp.value,
                    value=f.value, unit=f.unit, concept=f.source_concept, accession=f.accession,
                    period_end=f.period.end, filed=f.filed,
                )  # fmt: skip
        return FactResult(found=False, metric=m.value, fiscal_year=fiscal_year, fiscal_period=fp)

    def filing_metadata(self, ticker: str, fiscal_years: list[int]) -> list[FilingInfo]:
        """Form, fiscal period, period end and filing date of one company's stored 10-K and
        10-Q filings. Exact values from the filings table, no search."""
        if not 1 <= len(fiscal_years) <= MAX_YEARS:
            raise ToolInputError(f"give 1 to {MAX_YEARS} fiscal years")
        company = self._company(ticker)
        rows = self._filings.filings(
            company.cik, fiscal_years=tuple(fiscal_years), as_of=self._as_of
        )
        out = []
        for r in rows:
            name = r.ticker or company.ticker or company.cik
            # one self-contained sentence: the quote check sees only the claim and the quote
            text = (
                f"{name} filed its {r.form} for fiscal year {r.fiscal_year} (fiscal period "
                f"{r.fiscal_period.value}, period ended {r.period_end.isoformat()}) with the SEC "
                f"on {r.filed.isoformat()}, accession {r.accession}."
            )
            out.append(
                FilingInfo(
                    chunk_id=f"filing:{r.accession}",
                    company=name,
                    form=r.form,
                    accession=r.accession,
                    fiscal_year=r.fiscal_year,
                    fiscal_period=r.fiscal_period.value,
                    period_end=r.period_end,
                    filed=r.filed,
                    text=text,
                )  # fmt: skip
            )
        return out
