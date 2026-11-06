import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from filingcheck.adapters.sec.xbrl import normalize_companyfacts
from filingcheck.domain.models import FiscalPeriod, Metric

FIXTURE = Path(__file__).parents[2] / "fixtures" / "sec" / "aapl_companyfacts.json"


def _entry(accn: str, fy: Any, fp: Any, start: str | None, end: str, val: Any, **kw: Any) -> dict:
    e = {"accn": accn, "form": "10-K", "fy": fy, "fp": fp, "end": end, "val": val}
    e["filed"] = kw.pop("filed", "2025-01-01")
    if start:
        e["start"] = start
    return {**e, **kw}


def _raw(concept: str, *entries: dict, unit: str = "USD") -> dict:
    return {"cik": 320193, "facts": {"us-gaap": {concept: {"units": {unit: list(entries)}}}}}


def _annual(accn: str = "a1", val: Any = 100, **kw: Any) -> dict:
    return _entry(accn, 2025, "FY", "2024-10-01", "2025-09-30", val, **kw)


# ---- real recorded Apple file ------------------------------------------------


def apple() -> list:
    return normalize_companyfacts(json.loads(FIXTURE.read_text()))


def _one(facts: list, metric: Metric, fy: int, fp: FiscalPeriod) -> Any:
    hits = [f for f in facts if f.metric is metric and f.period.fiscal_year == fy]
    hits = [f for f in hits if f.period.fiscal_period is fp]
    assert len(hits) == 1, hits
    return hits[0]


def test_apple_fy2024_revenue_is_the_reported_figure_with_citation_fields() -> None:
    f = _one(apple(), Metric.REVENUE, 2024, FiscalPeriod.FY)
    assert f.value == Decimal("391035000000")
    assert f.cik == "0000320193"
    assert f.accession == "0000320193-24-000123"
    assert f.form == "10-K"
    assert f.period.start == date(2023, 10, 1) and f.period.end == date(2024, 9, 28)
    assert f.source_concept == "RevenueFromContractWithCustomerExcludingAssessedTax"
    assert f.unit == "USD"


def test_apple_fiscal_q3_is_calendar_q2() -> None:
    f = _one(apple(), Metric.REVENUE, 2026, FiscalPeriod.Q3)
    assert f.value == Decimal("109417000000")
    assert f.period.end == date(2026, 6, 27)  # fiscal Q3 ends in calendar June


def test_apple_has_no_duplicate_periods() -> None:
    keys = [(f.metric, f.period.fiscal_year, f.period.fiscal_period) for f in apple()]
    assert len(keys) == len(set(keys))


def test_apple_ytd_and_comparative_values_are_not_emitted() -> None:
    for f in apple():
        if f.period.start is None:
            continue
        days = (f.period.end - f.period.start).days
        quarter = f.period.fiscal_period is not FiscalPeriod.FY
        assert (80 <= days <= 100) if quarter else (350 <= days <= 380), f


def test_apple_covers_all_ten_metrics() -> None:
    assert {f.metric for f in apple()} == set(Metric)


def test_apple_balance_sheet_facts_are_instants() -> None:
    f = _one(apple(), Metric.TOTAL_ASSETS, 2025, FiscalPeriod.FY)
    assert f.period.start is None and f.period.end == date(2025, 9, 27)


# ---- rules, on small synthetic input ----------------------------------------


def test_fact_without_fiscal_year_or_period_is_skipped() -> None:
    raw = _raw(
        "NetIncomeLoss",
        {**_annual("a1"), "fy": None},
        _entry("a2", 2025, None, "2024-10-01", "2025-09-30", 1),
    )
    assert normalize_companyfacts(raw) == []


def test_latest_filed_wins_for_the_same_period() -> None:
    raw = _raw(
        "NetIncomeLoss",
        _annual("orig", 100, filed="2025-11-01"),
        _annual("amend", 90, filed="2026-02-01", form="10-K/A"),
    )
    [fact] = normalize_companyfacts(raw)
    assert (fact.value, fact.accession) == (Decimal(90), "amend")


def test_tag_priority_decides_when_two_tags_cover_one_period() -> None:
    raw = _raw("Revenues", _annual("a1", 1))
    raw["facts"]["us-gaap"]["RevenueFromContractWithCustomerExcludingAssessedTax"] = {
        "units": {"USD": [_annual("a1", 2)]}
    }
    [fact] = normalize_companyfacts(raw)
    assert fact.value == Decimal(2)


def test_unmapped_concepts_are_ignored() -> None:
    assert normalize_companyfacts(_raw("SomethingElse", _annual())) == []


def test_annual_filing_ignores_a_quarter_length_value() -> None:
    q4 = _entry("a1", 2025, "FY", "2025-07-01", "2025-09-30", 5)  # 91 days under fp=FY
    assert normalize_companyfacts(_raw("NetIncomeLoss", q4)) == []


def test_eps_keeps_its_unit_and_decimal_value() -> None:
    raw = _raw("EarningsPerShareDiluted", _annual("a1", 6.08), unit="USD/shares")
    [fact] = normalize_companyfacts(raw)
    assert fact.unit == "USD/shares" and fact.value == Decimal("6.08")


def test_untracked_concept_dated_after_period_end_does_not_drop_the_filing() -> None:
    # A subsequent-event fact (e.g. a dividend declared after year end) carries a later
    # end date in the same accession. It must not hide the filing's real current period.
    raw = _raw("Revenues", _annual("a1", 500))
    raw["facts"]["us-gaap"]["DividendsPayableCurrentAndNoncurrent"] = {
        "units": {"USD": [_entry("a1", 2025, "FY", None, "2025-11-15", 7)]}
    }
    facts = normalize_companyfacts(raw)
    assert [f.value for f in facts] == [Decimal(500)]
