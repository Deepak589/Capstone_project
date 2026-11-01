"""Build labelled claims from stored XBRL facts.

True claims restate a fact. False ones perturb the number, the period or the direction.
Not Enough Info claims ask about a period the company has not reported. Output depends only
on the facts and the seed, so a run can be repeated exactly.
"""

from __future__ import annotations

import random
from collections.abc import Mapping, Sequence
from datetime import timedelta
from decimal import Decimal

from filingcheck.domain.models import (
    Citation,
    CitationKind,
    Claim,
    ClaimType,
    Company,
    Fact,
    FiscalPeriod,
    Label,
    LabelledClaim,
    Metric,
    Period,
)

_FACTORS = [Decimal(f) for f in ("0.5", "0.8", "0.9", "1.1", "1.2", "1.5")]
_NAMES = {
    Metric.REVENUE: "revenue",
    Metric.NET_INCOME: "net income",
    Metric.OPERATING_INCOME: "operating income",
    Metric.EPS_BASIC: "basic earnings per share",
    Metric.EPS_DILUTED: "diluted earnings per share",
    Metric.TOTAL_ASSETS: "total assets",
    Metric.TOTAL_LIABILITIES: "total liabilities",
    Metric.CASH: "cash and cash equivalents",
    Metric.OPERATING_CASH_FLOW: "operating cash flow",
    Metric.RND_EXPENSE: "research and development expense",
}


def _money(value: Decimal, unit: str) -> str:
    if unit == "USD/shares":
        return f"${value:.2f} per share"
    sign, v = ("-" if value < 0 else ""), abs(value)
    if v >= 10**9:
        return f"{sign}${v / 10**9:.1f} billion"
    return f"{sign}${v / 10**6:.1f} million"


def _when(p: Period) -> str:
    year = f"fiscal {p.fiscal_year}"
    return year if p.fiscal_period is FiscalPeriod.FY else f"{p.fiscal_period.value} {year}"


def _cite(f: Fact) -> Citation:
    return Citation(
        kind=CitationKind.XBRL,
        accession=f.accession,
        concept=f.source_concept,
        value=f.value,
        period=f.period,
    )


def _value_claim(
    co: Company, f: Fact, period: Period, value: Decimal, suffix: str, label: Label, how: str | None
) -> LabelledClaim:
    who = co.ticker or co.cik
    text = f"{co.name} reported {_NAMES[f.metric]} of {_money(value, f.unit)} in {_when(period)}."
    p = period.fiscal_period.value
    return LabelledClaim(
        claim=Claim(
            id=f"{who}-{f.metric.value}-{period.fiscal_year}{p}-{suffix}",
            text=text,
            claim_type=ClaimType.NUMERIC,
            company=who,
            metric=f.metric,
            period=period,
            asserted_value=value,
        ),
        label=label,
        perturbation=how,
        evidence=(_cite(f),),
    )


def _direction_claim(co: Company, cur: Fact, prev: Fact, say_up: bool) -> LabelledClaim:
    who = co.ticker or co.cik
    really_up = cur.value > prev.value
    word = "increased" if say_up else "decreased"
    ref = say_up != really_up
    p = cur.period
    return LabelledClaim(
        claim=Claim(
            id=f"{who}-{cur.metric.value}-{p.fiscal_year}{p.fiscal_period.value}-dir-"
            f"{'ref' if ref else 'sup'}",
            text=f"{co.name}'s {_NAMES[cur.metric]} {word} in {_when(p)} "
            f"compared with {_when(prev.period)}.",
            claim_type=ClaimType.NUMERIC,
            company=who,
            metric=cur.metric,
            period=p,
        ),
        label=Label.REFUTED if ref else Label.SUPPORTED,
        perturbation="direction" if ref else None,
        evidence=(_cite(cur), _cite(prev)),
    )


def _key(f: Fact) -> tuple[str, int, str]:
    return (f.metric.value, f.period.fiscal_year, f.period.fiscal_period.value)


def build_test_set(
    facts_by_company: Mapping[Company, Sequence[Fact]],
    *,
    seed: int,
    per_company: int,
    years: int = 3,
) -> list[LabelledClaim]:
    """Up to `per_company` facts are sampled per company; each yields a true claim, a wrong-number
    claim, a wrong-period claim and a true/false direction pair where the data allows. Each
    company also gets one Not Enough Info claim for the year after its latest reported year.
    Claims cover the last `years` fiscal years (counted back from the latest full year); older
    facts only serve as the prior-year side of a direction claim."""
    rng = random.Random(seed)
    out: list[LabelledClaim] = []
    for co in sorted(facts_by_company, key=lambda c: c.cik):
        every = sorted(facts_by_company[co], key=_key)
        if not every:
            continue
        by_slot = {(f.metric, f.period.fiscal_year, f.period.fiscal_period): f for f in every}
        full_years = [
            f.period.fiscal_year for f in every if f.period.fiscal_period is FiscalPeriod.FY
        ]
        newest_full = max(full_years or [f.period.fiscal_year for f in every])
        facts = [f for f in every if f.period.fiscal_year > newest_full - years]
        sample = sorted(rng.sample(facts, min(per_company, len(facts))), key=_key)
        for f in sample:
            p = f.period
            out.append(_value_claim(co, f, p, f.value, "sup", Label.SUPPORTED, None))

            wrong = f.value * rng.choice(_FACTORS)
            if _money(wrong, f.unit) != _money(f.value, f.unit):
                out.append(_value_claim(co, f, p, wrong, "num", Label.REFUTED, "number"))

            others = [
                o
                for o in facts
                if o.metric is f.metric
                and o.period.fiscal_period is p.fiscal_period
                and _money(o.value, o.unit) != _money(f.value, f.unit)
                and o.period != p
            ]
            if others:
                o = rng.choice(others)
                out.append(_value_claim(co, f, p, o.value, "per", Label.REFUTED, "period"))

            prev = by_slot.get((f.metric, p.fiscal_year - 1, p.fiscal_period))
            if prev is not None and prev.value != f.value:
                out.append(_direction_claim(co, f, prev, say_up=True))
                out.append(_direction_claim(co, f, prev, say_up=False))

        base = sample[0]
        latest = max(f.period.fiscal_year for f in facts)
        gap = Period(
            fiscal_year=latest + 1,
            fiscal_period=FiscalPeriod.FY,
            end=base.period.end + timedelta(days=365 * (latest + 1 - base.period.fiscal_year)),
        )
        nei = _value_claim(
            co,
            base,
            gap,
            base.value * rng.choice(_FACTORS),
            "nei",
            Label.NOT_ENOUGH_INFO,
            "unreported_period",
        )
        out.append(nei.model_copy(update={"evidence": ()}))
    return out
