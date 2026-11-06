"""Build labelled claims from stored XBRL facts.

True claims restate a fact. False ones perturb the number, the period or the direction, plus
one "hard negative" per fact (a 2-3% error, a million/billion slip, a flipped sign, or basic
EPS stated as diluted) because a 0.5-1.5x error is too easy to catch.
Not Enough Info claims ask about a period the company has not reported. Output depends only
on the facts, the seed and `as_of`, so a run can be repeated exactly.
"""

from __future__ import annotations

import random
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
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
_SMALL = [Decimal(f) for f in ("0.97", "0.98", "1.02", "1.03")]
_CAN_BE_NEGATIVE = {
    Metric.NET_INCOME,
    Metric.OPERATING_INCOME,
    Metric.OPERATING_CASH_FLOW,
    Metric.EPS_BASIC,
    Metric.EPS_DILUTED,
}
_EPS_PAIR = {Metric.EPS_BASIC: Metric.EPS_DILUTED, Metric.EPS_DILUTED: Metric.EPS_BASIC}
_LOSS = {Metric.NET_INCOME: "a net loss", Metric.OPERATING_INCOME: "an operating loss"}
_NAMES = {
    Metric.REVENUE: "revenue",
    Metric.NET_INCOME: "net income",
    Metric.OPERATING_INCOME: "operating income",
    Metric.EPS_BASIC: "basic earnings",
    Metric.EPS_DILUTED: "diluted earnings",
    Metric.TOTAL_ASSETS: "total assets",
    Metric.TOTAL_LIABILITIES: "total liabilities",
    Metric.CASH: "cash and cash equivalents",
    Metric.OPERATING_CASH_FLOW: "operating cash flow",
    Metric.RND_EXPENSE: "research and development expense",
}


def _money(value: Decimal, unit: str) -> str:
    sign, v = ("-" if value < 0 else ""), abs(value)
    if unit == "USD/shares":
        return f"{sign}${v:.2f} per share"
    if v >= 10**9:
        return f"{sign}${v / 10**9:.1f} billion"
    return f"{sign}${v / 10**6:.1f} million"


def _say(metric: Metric, value: Decimal, unit: str) -> str:
    """'revenue of $1.0 billion', or 'a net loss of $1.0 billion' for negative income."""
    if value < 0 and metric in _LOSS:
        return f"{_LOSS[metric]} of {_money(-value, unit)}"
    return f"{_NAMES[metric]} of {_money(value, unit)}"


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
    text = f"{co.name} reported {_say(f.metric, value, f.unit)} in {_when(period)}."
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
    per = " per share" if cur.unit == "USD/shares" else ""
    ref = say_up != really_up
    p = cur.period
    return LabelledClaim(
        claim=Claim(
            id=f"{who}-{cur.metric.value}-{p.fiscal_year}{p.fiscal_period.value}-dir-"
            f"{'ref' if ref else 'sup'}",
            text=f"{co.name}'s {_NAMES[cur.metric]}{per} {word} in {_when(p)} "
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


def _hard_negative(
    co: Company,
    f: Fact,
    by_slot: Mapping[tuple[Metric, int, FiscalPeriod], Fact],
    rng: random.Random,
) -> LabelledClaim | None:
    """One realistic error per fact, picked at random among those that apply and change the text."""
    p, shown = f.period, _say(f.metric, f.value, f.unit)
    options: list[tuple[str, Decimal]] = [("small", f.value * rng.choice(_SMALL))]
    if f.unit == "USD":
        options.append(("scale", f.value / 1000 if abs(f.value) >= 10**9 else f.value * 1000))
    if f.metric in _CAN_BE_NEGATIVE and f.value != 0:
        options.append(("sign", -f.value))
    twin = (
        by_slot.get((_EPS_PAIR[f.metric], p.fiscal_year, p.fiscal_period))
        if f.metric in _EPS_PAIR
        else None
    )
    if twin is not None:
        options.append(("eps_swap", twin.value))
    options = [(k, v) for k, v in options if _say(f.metric, v, f.unit) != shown]
    if not options:
        return None
    kind, value = rng.choice(options)
    return _value_claim(co, f, p, value, kind, Label.REFUTED, kind)


def _key(f: Fact) -> tuple[str, int, str]:
    return (f.metric.value, f.period.fiscal_year, f.period.fiscal_period.value)


def build_test_set(
    facts_by_company: Mapping[Company, Sequence[Fact]],
    *,
    seed: int,
    per_company: int,
    years: int = 3,
    as_of: date | None = None,
) -> list[LabelledClaim]:
    """Up to `per_company` facts are sampled per company; each yields a true claim, a wrong-number
    claim, a wrong-period claim and a true/false direction pair where the data allows. Each
    (metric, period type) among the sampled facts also gets one Not Enough Info claim for the year
    after the latest one reported, which no stored fact can answer.
    Claims cover the last `years` fiscal years (counted back from the latest full year); older
    facts only serve as the prior-year side of a direction claim.
    `as_of` keeps only facts filed on or before that date, so labels match what was public that
    day (a Not Enough Info claim would otherwise turn Supported once the next filing lands)."""
    rng = random.Random(seed)
    out: list[LabelledClaim] = []
    for co in sorted(facts_by_company, key=lambda c: c.cik):
        every = sorted(
            (f for f in facts_by_company[co] if as_of is None or f.filed <= as_of), key=_key
        )
        if not every:
            continue
        by_slot = {(f.metric, f.period.fiscal_year, f.period.fiscal_period): f for f in every}
        full_years = [
            f.period.fiscal_year for f in every if f.period.fiscal_period is FiscalPeriod.FY
        ]
        newest_full = max(full_years or [f.period.fiscal_year for f in every])
        facts = [f for f in every if f.period.fiscal_year > newest_full - years]
        asked: set[tuple[Metric, FiscalPeriod]] = set()
        sample = sorted(rng.sample(facts, min(per_company, len(facts))), key=_key)
        for f in sample:
            p = f.period
            out.append(_value_claim(co, f, p, f.value, "sup", Label.SUPPORTED, None))

            wrong = f.value * rng.choice(_FACTORS)
            if _say(f.metric, wrong, f.unit) != _say(f.metric, f.value, f.unit):
                out.append(_value_claim(co, f, p, wrong, "num", Label.REFUTED, "number"))

            others = [
                o
                for o in facts
                if o.metric is f.metric
                and o.period.fiscal_period is p.fiscal_period
                and _say(o.metric, o.value, o.unit) != _say(f.metric, f.value, f.unit)
                and o.period != p
            ]
            if others:
                o = rng.choice(others)
                out.append(_value_claim(co, f, p, o.value, "per", Label.REFUTED, "period"))

            prev = by_slot.get((f.metric, p.fiscal_year - 1, p.fiscal_period))
            # skip losses: "net income increased" from a $5B to a $3B loss is ambiguous wording
            if prev is not None and prev.value != f.value and min(prev.value, f.value) >= 0:
                out.append(_direction_claim(co, f, prev, say_up=True))
                out.append(_direction_claim(co, f, prev, say_up=False))

            hard = _hard_negative(co, f, by_slot, rng)
            if hard is not None:
                out.append(hard)

            if (f.metric, p.fiscal_period) not in asked:
                asked.add((f.metric, p.fiscal_period))
                ahead = 1 + max(
                    o.period.fiscal_year
                    for o in every
                    if o.metric is f.metric and o.period.fiscal_period is p.fiscal_period
                )
                gap = Period(
                    fiscal_year=ahead,
                    fiscal_period=p.fiscal_period,
                    end=p.end + timedelta(days=365 * (ahead - p.fiscal_year)),
                )
                value = f.value * rng.choice(_FACTORS)
                nei = _value_claim(
                    co, f, gap, value, "nei", Label.NOT_ENOUGH_INFO, "unreported_period"
                )
                out.append(nei.model_copy(update={"evidence": ()}))

    return out
