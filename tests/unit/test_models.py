from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from filingcheck.domain.models import (
    Citation,
    CitationKind,
    Company,
    FiscalPeriod,
    Label,
    Period,
    Verdict,
)


def test_cik_is_zero_padded() -> None:
    assert Company(cik=320193, name="Apple Inc.").cik == "0000320193"


@pytest.mark.parametrize("bad", ["abc", "12345678901", "-1"])
def test_invalid_cik_rejected(bad: str) -> None:
    with pytest.raises(ValidationError):
        Company(cik=bad, name="x")


def test_period_start_after_end_rejected() -> None:
    with pytest.raises(ValidationError):
        Period(
            fiscal_year=2024,
            fiscal_period=FiscalPeriod.FY,
            start=date(2024, 12, 31),
            end=date(2024, 1, 1),
        )


def _xbrl_citation() -> Citation:
    return Citation(
        kind=CitationKind.XBRL,
        accession="0000320193-24-000123",
        concept="Revenues",
        value=Decimal("391035000000"),
    )


def test_supported_verdict_requires_citation() -> None:
    with pytest.raises(ValidationError):
        Verdict(claim_id="c1", label=Label.SUPPORTED, confidence=0.9)


def test_not_enough_info_needs_no_citation() -> None:
    v = Verdict(claim_id="c1", label=Label.NOT_ENOUGH_INFO, confidence=0.2)
    assert v.citations == ()


def test_supported_with_citation_ok() -> None:
    v = Verdict(claim_id="c1", label=Label.SUPPORTED, confidence=0.9, citations=(_xbrl_citation(),))
    assert v.label is Label.SUPPORTED


def test_xbrl_citation_needs_concept_and_value() -> None:
    with pytest.raises(ValidationError):
        Citation(kind=CitationKind.XBRL, accession="a")


def test_filing_citation_needs_text_span() -> None:
    with pytest.raises(ValidationError):
        Citation(kind=CitationKind.FILING, accession="a", section="Item 1A")


def test_prediction_may_be_supported_without_citation_so_baselines_can_be_scored() -> None:
    from filingcheck.domain.models import Prediction

    p = Prediction(claim_id="c1", label=Label.SUPPORTED, confidence=0.9)
    assert p.citations == () and p.error is None
