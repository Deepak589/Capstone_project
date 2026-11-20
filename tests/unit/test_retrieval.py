from datetime import date

import pytest
from pydantic import ValidationError

from filingcheck.domain.models import Claim, ClaimType, Company, FiscalPeriod, Period
from filingcheck.domain.retrieval import (
    RetrievalFilter,
    Section,
    filter_for_claim,
)

APPLE = Company(cik="320193", ticker="AAPL", name="Apple Inc.")


def _claim(ctype: ClaimType, fp: FiscalPeriod = FiscalPeriod.FY) -> Claim:
    return Claim(
        id="c1",
        text="Revenue grew 2% in fiscal 2024",
        claim_type=ctype,
        period=Period(fiscal_year=2024, fiscal_period=fp, end=date(2024, 9, 28)),
    )


def test_filter_requires_company() -> None:
    with pytest.raises(ValidationError):
        RetrievalFilter(ciks=())


def test_claim_year_and_prior_year_with_boost() -> None:
    f = filter_for_claim(_claim(ClaimType.NUMERIC), APPLE)
    assert f.ciks == ("0000320193",)
    assert f.fiscal_years == (2024, 2023)
    assert f.prefer_fiscal_year == 2024
    assert f.fiscal_periods == ()  # full-year claim: no period filter


def test_quarter_claim_filters_period() -> None:
    f = filter_for_claim(_claim(ClaimType.NUMERIC, FiscalPeriod.Q2), APPLE)
    assert f.fiscal_periods == (FiscalPeriod.Q2,)


def test_section_is_a_boost_not_a_filter() -> None:
    # A misrouted section must not hide evidence, so sections only rank.
    assert Section.MDNA in filter_for_claim(_claim(ClaimType.NUMERIC), APPLE).prefer_sections
    assert filter_for_claim(_claim(ClaimType.QUALITATIVE), APPLE).prefer_sections == ()
    risk = filter_for_claim(
        _claim(ClaimType.QUALITATIVE), APPLE, prefer_sections=(Section.RISK_FACTORS,)
    )
    assert risk.prefer_sections == (Section.RISK_FACTORS,)
    assert "sections" not in RetrievalFilter.model_fields


def test_filters_are_never_relaxed() -> None:
    # No relaxation ladder: too few hits means Not Enough Info, not looser filters.
    with pytest.raises(ValidationError):
        RetrievalFilter(ciks=("0000320193",), relaxation_level=1)  # type: ignore[call-arg]


def test_any_company_is_explicit_and_exclusive() -> None:
    # only the plain-RAG baseline searches across companies, and it has to say so
    assert RetrievalFilter(any_company=True).ciks == ()
    with pytest.raises(ValidationError):
        RetrievalFilter(ciks=("0000320193",), any_company=True)
