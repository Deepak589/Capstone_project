from datetime import date

import pytest
from pydantic import ValidationError

from filingcheck.domain.models import Claim, ClaimType, Company, FiscalPeriod, Period
from filingcheck.domain.retrieval import (
    RetrievalFilter,
    Section,
    filter_for_claim,
    relaxation_ladder,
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


def test_section_defaults_by_claim_type() -> None:
    assert Section.MDNA in filter_for_claim(_claim(ClaimType.NUMERIC), APPLE).sections
    assert filter_for_claim(_claim(ClaimType.QUALITATIVE), APPLE).sections == ()
    risk = filter_for_claim(_claim(ClaimType.QUALITATIVE), APPLE, sections=(Section.RISK_FACTORS,))
    assert risk.sections == (Section.RISK_FACTORS,)


def test_ladder_relaxes_in_order_and_never_drops_company() -> None:
    start = filter_for_claim(_claim(ClaimType.NUMERIC, FiscalPeriod.Q2), APPLE)
    ladder = relaxation_ladder(start)
    assert [f.relaxation_level for f in ladder] == [0, 1, 2, 3]
    assert ladder[1].sections == ()
    assert ladder[2].fiscal_years == (2022, 2023, 2024, 2025)
    assert ladder[3].fiscal_periods == ()
    assert all(f.ciks == ("0000320193",) for f in ladder)
    assert all(f.forms == start.forms for f in ladder)


def test_ladder_skips_no_op_steps() -> None:
    bare = RetrievalFilter(ciks=("0000320193",))
    assert len(relaxation_ladder(bare)) == 1
