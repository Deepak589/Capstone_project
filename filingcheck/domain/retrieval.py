"""Retrieval models and filtering rules. Pure logic: no SQL, no vector store."""

from __future__ import annotations

import hashlib
from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from filingcheck.domain.models import Claim, ClaimType, Company, FiscalPeriod


class Section(StrEnum):
    """Canonical filing sections. 10-K and 10-Q item numbers map onto these."""

    BUSINESS = "business"
    RISK_FACTORS = "risk_factors"
    MDNA = "mdna"
    MARKET_RISK = "market_risk"
    FINANCIAL_STATEMENTS = "financial_statements"
    NOTES = "notes"
    OTHER = "other"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Block(_Frozen):
    """One paragraph or one whole table of filing text."""

    text: str
    is_table: bool = False


class FilingSection(_Frozen):
    section: Section
    title: str  # "Item 1A. Risk Factors"; "" for text outside any item
    blocks: tuple[Block, ...]


class Filing(_Frozen):
    """One 10-K / 10-Q / 8-K document and the period it reports on."""

    cik: str
    ticker: str | None = None
    form: str
    accession: str
    filed: date
    fiscal_year: int
    fiscal_period: FiscalPeriod
    period_end: date
    url: str


class ChunkMetadata(_Frozen):
    cik: str
    ticker: str | None = None
    form: str
    accession: str
    filed: date
    fiscal_year: int
    fiscal_period: FiscalPeriod
    period_end: date
    section: Section
    section_title: str = ""
    is_table: bool = False
    chunk_index: int = Field(ge=0)
    parent_id: str | None = None


class Chunk(_Frozen):
    id: str
    text: str
    metadata: ChunkMetadata


def text_hash(text: str) -> str:
    """The `chunk_hash` stored with every chunk."""
    return hashlib.sha256(text.encode()).hexdigest()


class FilingRecord(_Frozen):
    """One row of the `filings` table: what was parsed for a filing, and how.

    `parse_hash` fingerprints the parser output (sections and blocks) the stored chunks came
    from; None for a legacy filing whose chunks are not yet verified against the parser.
    `n_chunks` is what is stored: a store recounts it on write."""

    accession: str
    cik: str
    ticker: str | None = None
    form: str
    filed: date
    fiscal_year: int
    fiscal_period: FiscalPeriod
    period_end: date
    chunker_version: str
    parse_hash: str | None = None
    n_blocks: int | None = None
    n_chunks: int = 0


class RetrievalFilter(_Frozen):
    """Hard filters narrow the candidate set and are never relaxed: too few hits
    means Not Enough Info. `prefer_*` fields only boost ranking."""

    ciks: tuple[str, ...] = ()
    any_company: bool = False  # plain-RAG baseline only: no company filter
    forms: tuple[str, ...] = ()
    fiscal_years: tuple[int, ...] = ()
    fiscal_periods: tuple[FiscalPeriod, ...] = ()
    as_of: date | None = None  # only filings filed on or before this date (reproducible evals)
    prefer_sections: tuple[Section, ...] = ()
    prefer_fiscal_year: int | None = None

    @model_validator(mode="after")
    def _company_required(self) -> RetrievalFilter:
        # The product always filters by company: an unresolved company goes to Not Enough
        # Info. Only the plain-RAG baseline searches everything, and must ask for it.
        if self.any_company == bool(self.ciks):
            raise ValueError("RetrievalFilter needs CIKs, or any_company=True without CIKs")
        return self


class RetrievedChunk(_Frozen):
    chunk: Chunk
    score: float


YEAR_BOOST = SECTION_BOOST = 0.2  # ponytail: fixed multipliers; tune on the S3 retrieval set


def boosted(score: float, meta: ChunkMetadata, filt: RetrievalFilter) -> float:
    """Soft boosts for the exact claim year and preferred sections: they reorder, never
    filter, so a misrouted claim still finds its evidence."""
    boost = 1.0
    if filt.prefer_fiscal_year is not None and meta.fiscal_year == filt.prefer_fiscal_year:
        boost += YEAR_BOOST
    if meta.section in filt.prefer_sections:
        boost += SECTION_BOOST
    return score * boost


_DEFAULT_SECTIONS: dict[ClaimType, tuple[Section, ...]] = {
    ClaimType.NUMERIC: (Section.MDNA, Section.FINANCIAL_STATEMENTS, Section.NOTES),
    ClaimType.QUALITATIVE: (),  # router narrows by topic (e.g. risk -> RISK_FACTORS)
}


def filter_for_claim(
    claim: Claim,
    company: Company,
    *,
    forms: tuple[str, ...] = ("10-K", "10-Q"),
    prefer_sections: tuple[Section, ...] | None = None,
) -> RetrievalFilter:
    """Build the starting filter from a claim's resolved company and period.

    Default year set = claim year and the year before, because many claims
    compare against the prior year. The exact claim year gets a soft boost.
    """
    years: tuple[int, ...] = ()
    periods: tuple[FiscalPeriod, ...] = ()
    prefer: int | None = None
    if claim.period is not None:
        fy = claim.period.fiscal_year
        years = (fy, fy - 1)
        prefer = fy
        if claim.period.fiscal_period is not FiscalPeriod.FY:
            periods = (claim.period.fiscal_period,)
    return RetrievalFilter(
        ciks=(company.cik,),
        forms=forms,
        fiscal_years=years,
        fiscal_periods=periods,
        prefer_sections=(
            _DEFAULT_SECTIONS[claim.claim_type] if prefer_sections is None else prefer_sections
        ),
        prefer_fiscal_year=prefer,
    )
