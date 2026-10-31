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
    """Hard filters narrow the candidate set; `prefer_fiscal_year` only boosts."""

    ciks: tuple[str, ...]
    forms: tuple[str, ...] = ()
    fiscal_years: tuple[int, ...] = ()
    fiscal_periods: tuple[FiscalPeriod, ...] = ()
    sections: tuple[Section, ...] = ()
    prefer_fiscal_year: int | None = None
    relaxation_level: int = 0

    @model_validator(mode="after")
    def _company_required(self) -> RetrievalFilter:
        # Company is a hard filter that is never relaxed. Cross-company search
        # is a different use case and must be asked for explicitly elsewhere.
        if not self.ciks:
            raise ValueError("RetrievalFilter needs at least one CIK")
        return self


class RetrievedChunk(_Frozen):
    chunk: Chunk
    score: float
    relaxation_level: int = 0


_DEFAULT_SECTIONS: dict[ClaimType, tuple[Section, ...]] = {
    ClaimType.NUMERIC: (Section.MDNA, Section.FINANCIAL_STATEMENTS, Section.NOTES),
    ClaimType.QUALITATIVE: (),  # router narrows by topic (e.g. risk -> RISK_FACTORS)
}


def filter_for_claim(
    claim: Claim,
    company: Company,
    *,
    forms: tuple[str, ...] = ("10-K", "10-Q"),
    sections: tuple[Section, ...] | None = None,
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
        sections=_DEFAULT_SECTIONS[claim.claim_type] if sections is None else sections,
        prefer_fiscal_year=prefer,
    )


def relaxation_ladder(start: RetrievalFilter) -> list[RetrievalFilter]:
    """Progressively looser filters, tried in order when too few hits come back.

    Level 0: as given. 1: drop section. 2: widen years by one on each side.
    3: drop fiscal period. Company and form are never relaxed. Steps that
    would not change anything are skipped.
    """
    ladder = [start]
    current = start

    def step(**changes: object) -> None:
        nonlocal current
        nxt = current.model_copy(update=changes)
        if nxt.model_dump(exclude={"relaxation_level"}) != current.model_dump(
            exclude={"relaxation_level"}
        ):
            current = nxt.model_copy(update={"relaxation_level": len(ladder)})
            ladder.append(current)

    step(sections=())
    if current.fiscal_years:
        lo, hi = min(current.fiscal_years), max(current.fiscal_years)
        step(fiscal_years=tuple(range(lo - 1, hi + 2)))
    step(fiscal_periods=())
    return ladder
