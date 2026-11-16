"""Retrieval models and filtering rules. Pure logic: no SQL, no vector store."""

from __future__ import annotations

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
    is_table: bool = False
    chunk_index: int = Field(ge=0)
    parent_id: str | None = None


class Chunk(_Frozen):
    id: str
    text: str
    metadata: ChunkMetadata


class RetrievalFilter(_Frozen):
    """Hard filters narrow the candidate set and are never relaxed: too few hits
    means Not Enough Info. `prefer_*` fields only boost ranking."""

    ciks: tuple[str, ...]
    forms: tuple[str, ...] = ()
    fiscal_years: tuple[int, ...] = ()
    fiscal_periods: tuple[FiscalPeriod, ...] = ()
    prefer_sections: tuple[Section, ...] = ()
    prefer_fiscal_year: int | None = None

    @model_validator(mode="after")
    def _company_required(self) -> RetrievalFilter:
        # Company is always required. Cross-company search is out of scope:
        # an unresolved company goes to Not Enough Info.
        if not self.ciks:
            raise ValueError("RetrievalFilter needs at least one CIK")
        return self


class RetrievedChunk(_Frozen):
    chunk: Chunk
    score: float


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
