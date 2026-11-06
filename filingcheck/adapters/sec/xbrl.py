"""Adapter: SEC companyfacts JSON -> canonical `Fact`s (the XBRL tag normalizer).

Two things about the raw data drive the design (see docs/decisions.md):
- `fy`/`fp` on an entry describe the FILING that reported it, not the value's own
  period (the FY2024 10-K also carries FY2022 figures labelled fy=2024, fp=FY).
  So we only keep the value that is the current period of its own filing.
- 10-Qs also report year-to-date values (6 and 9 months). `Period` has no way to
  express them, so they are dropped.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from filingcheck.adapters.sec.endpoints import normalize_cik
from filingcheck.domain.models import Fact, FiscalPeriod, Metric, Period

# Highest priority first. Companies switch tags over time, so priority is applied
# per period: a lower-priority tag only fills periods the better tags don't cover.
TAGS: dict[Metric, tuple[str, ...]] = {
    Metric.REVENUE: (
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "Revenues",
        "SalesRevenueNet",
    ),
    Metric.NET_INCOME: ("NetIncomeLoss",),
    Metric.OPERATING_INCOME: ("OperatingIncomeLoss",),
    Metric.EPS_BASIC: ("EarningsPerShareBasic",),
    Metric.EPS_DILUTED: ("EarningsPerShareDiluted",),
    Metric.TOTAL_ASSETS: ("Assets",),
    Metric.TOTAL_LIABILITIES: ("Liabilities",),
    Metric.CASH: ("CashAndCashEquivalentsAtCarryingValue",),
    Metric.OPERATING_CASH_FLOW: ("NetCashProvidedByUsedInOperatingActivities",),
    Metric.RND_EXPENSE: ("ResearchAndDevelopmentExpense",),
}

_ANNUAL_DAYS = range(350, 381)
_QUARTER_DAYS = range(80, 101)
_PERIODS = {p.value: p for p in FiscalPeriod}

_Key = tuple[int, FiscalPeriod]


def normalize_companyfacts(raw: dict[str, Any]) -> list[Fact]:
    concepts: dict[str, Any] = raw.get("facts", {}).get("us-gaap", {})
    cik = normalize_cik(raw["cik"])
    latest_end = _latest_end_per_filing(concepts)
    facts: list[Fact] = []
    for metric, tags in TAGS.items():
        chosen: dict[_Key, Fact] = {}
        for tag in tags:
            for key, fact in _tag_facts(cik, metric, tag, concepts.get(tag), latest_end).items():
                chosen.setdefault(key, fact)
        facts.extend(chosen.values())
    return facts


def _latest_end_per_filing(concepts: dict[str, Any]) -> dict[str, str]:
    """A filing's own period end = the latest end among the concepts we map. Untracked
    concepts are ignored: subsequent-event facts (dividends declared, debt issued after
    year end) carry later dates and would otherwise hide the filing's current period."""
    tracked = {tag for tags in TAGS.values() for tag in tags}
    latest: dict[str, str] = {}
    for name, concept in concepts.items():
        if name not in tracked:
            continue
        for entries in concept["units"].values():
            for e in entries:
                latest[e["accn"]] = max(latest.get(e["accn"], ""), e["end"])
    return latest


def _tag_facts(
    cik: str, metric: Metric, tag: str, concept: Any, latest_end: dict[str, str]
) -> dict[_Key, Fact]:
    out: dict[_Key, Fact] = {}
    for unit, entries in (concept or {}).get("units", {}).items():
        for e in entries:
            fact = _to_fact(cik, metric, tag, unit, e, latest_end)
            if fact is None:
                continue
            key = (fact.period.fiscal_year, fact.period.fiscal_period)
            # ponytail: latest-filed wins, so a 10-K/A replaces the original; no restatement history
            if key not in out or fact.filed > out[key].filed:
                out[key] = fact
    return out


def _to_fact(
    cik: str, metric: Metric, tag: str, unit: str, e: dict[str, Any], latest_end: dict[str, str]
) -> Fact | None:
    fp = _PERIODS.get(e.get("fp") or "")
    fy = e.get("fy")
    if fp is None or not isinstance(fy, int) or e["end"] != latest_end.get(e["accn"]):
        return None  # unlabelled, or a comparative from an earlier period
    start = date.fromisoformat(e["start"]) if e.get("start") else None
    end = date.fromisoformat(e["end"])
    if start is not None:
        days = (end - start).days
        if days not in (_ANNUAL_DAYS if fp is FiscalPeriod.FY else _QUARTER_DAYS):
            return None  # year-to-date, or a stub period
    return Fact(
        cik=cik,
        metric=metric,
        period=Period(fiscal_year=fy, fiscal_period=fp, start=start, end=end),
        value=Decimal(str(e["val"])),
        unit=unit,
        form=e["form"],
        accession=e["accn"],
        filed=date.fromisoformat(e["filed"]),
        source_concept=tag,
    )
