"""Core domain models. No I/O, no third-party SDKs: only pydantic."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Metric(StrEnum):
    """Canonical metrics. Raw XBRL tags are mapped to these by an adapter."""

    REVENUE = "revenue"
    NET_INCOME = "net_income"
    OPERATING_INCOME = "operating_income"
    EPS_BASIC = "eps_basic"
    EPS_DILUTED = "eps_diluted"
    TOTAL_ASSETS = "total_assets"
    TOTAL_LIABILITIES = "total_liabilities"
    CASH = "cash"
    OPERATING_CASH_FLOW = "operating_cash_flow"
    RND_EXPENSE = "rnd_expense"


class FiscalPeriod(StrEnum):
    FY = "FY"
    Q1 = "Q1"
    Q2 = "Q2"
    Q3 = "Q3"
    Q4 = "Q4"


class Label(StrEnum):
    SUPPORTED = "supported"
    REFUTED = "refuted"
    NOT_ENOUGH_INFO = "not_enough_info"


class ClaimType(StrEnum):
    NUMERIC = "numeric"
    QUALITATIVE = "qualitative"


class CitationKind(StrEnum):
    XBRL = "xbrl"
    FILING = "filing"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Company(_Frozen):
    cik: str = Field(description="SEC Central Index Key, zero-padded to 10 digits")
    ticker: str | None = None
    name: str

    @field_validator("cik", mode="before")
    @classmethod
    def _pad_cik(cls, v: Any) -> str:
        s = str(v).strip()
        if not s.isdigit() or len(s) > 10:
            raise ValueError(f"invalid CIK: {v!r}")
        return s.zfill(10)


class Period(_Frozen):
    """A reporting period. Fiscal labels and calendar dates are both explicit."""

    fiscal_year: int = Field(ge=1990, le=2100)
    fiscal_period: FiscalPeriod
    start: date | None = None  # None for instant facts (balance sheet)
    end: date

    @model_validator(mode="after")
    def _check_dates(self) -> Period:
        if self.start is not None and self.start > self.end:
            raise ValueError("period start is after end")
        return self


class Fact(_Frozen):
    """One reported value from SEC structured data."""

    cik: str
    metric: Metric
    period: Period
    value: Decimal
    unit: str  # e.g. "USD", "USD/shares"
    form: str  # e.g. "10-K", "10-Q"
    accession: str
    filed: date
    source_concept: str  # raw XBRL tag, kept for the citation


class Citation(_Frozen):
    kind: CitationKind
    accession: str
    url: str | None = None
    # XBRL citation
    concept: str | None = None
    value: Decimal | None = None
    period: Period | None = None
    # Filing-text citation
    section: str | None = None
    text_span: str | None = None

    @model_validator(mode="after")
    def _check_kind(self) -> Citation:
        if self.kind is CitationKind.XBRL and (self.concept is None or self.value is None):
            raise ValueError("XBRL citation needs concept and value")
        if self.kind is CitationKind.FILING and not self.text_span:
            raise ValueError("filing citation needs a text span")
        return self


def cite_fact(f: Fact) -> Citation:
    """The XBRL citation for one stored fact."""
    return Citation(
        kind=CitationKind.XBRL,
        accession=f.accession,
        concept=f.source_concept,
        value=f.value,
        period=f.period,
    )


class Claim(_Frozen):
    id: str
    text: str
    claim_type: ClaimType
    company: str | None = None  # name or ticker as written; resolved later
    metric: Metric | None = None
    period: Period | None = None
    asserted_value: Decimal | None = None
    char_start: int | None = None
    char_end: int | None = None


class Verdict(_Frozen):
    claim_id: str
    label: Label
    confidence: float = Field(ge=0.0, le=1.0)
    citations: tuple[Citation, ...] = ()
    rationale: str = ""

    @model_validator(mode="after")
    def _evidence_required(self) -> Verdict:
        # Core business rule: no citation, no Supported/Refuted.
        if self.label is not Label.NOT_ENOUGH_INFO and not self.citations:
            raise ValueError(f"{self.label} verdict requires at least one citation")
        return self


class SeenChunk(_Frozen):
    """A filing passage a verifier retrieved. Lets the eval tell a retrieval miss from a
    wrong abstention; the runner keeps only the chunk id in the saved result."""

    accession: str
    chunk_id: str
    text: str


class Prediction(_Frozen):
    """What a `Verifier` asserts about one claim, as scored by the eval. Unlike `Verdict` it
    allows Supported/Refuted without a citation: baselines answer without evidence, and the eval
    must score that answer. The product only ever shows a `Verdict`."""

    claim_id: str
    label: Label
    confidence: float = Field(ge=0.0, le=1.0)
    citations: tuple[Citation, ...] = ()
    rationale: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cached: bool = False  # answer came from the LLM cache (cost 0)
    error: str | None = None  # exception class name when the verifier failed and abstained
    seen: tuple[SeenChunk, ...] = ()  # passages retrieved for this claim (agent, plain_rag)
    steps: int = 0  # agent LLM steps and tool calls, logged so the caps can be audited
    tool_calls: int = 0
    cost_usd: float = 0.0  # agent only: tokens x model price, compared against the spend cap
    latency_s: float = 0.0  # wall time of verify(), set by the caller that timed it


class LabelledClaim(_Frozen):
    """A test-set claim with its gold label and the facts that justify it."""

    claim: Claim
    label: Label
    perturbation: str | None = None  # None = true claim; else how it was made false/unanswerable
    evidence: tuple[Citation, ...] = ()
