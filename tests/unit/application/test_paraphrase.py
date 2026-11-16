from datetime import date
from decimal import Decimal

import pytest

from filingcheck.application.paraphrase import check_rewrite, paraphrase_claims
from filingcheck.domain.models import (
    Claim,
    ClaimType,
    FiscalPeriod,
    Label,
    LabelledClaim,
    Metric,
    Period,
)
from tests.fakes import QueuedLLM

Q2_24 = Period(fiscal_year=2024, fiscal_period=FiscalPeriod.Q2, end=date(2024, 6, 30))
FY25 = Period(fiscal_year=2025, fiscal_period=FiscalPeriod.FY, end=date(2025, 12, 31))


def _lc(
    text: str,
    metric: Metric = Metric.CASH,
    period: Period = Q2_24,
    value: str | None = "10.9e9",
    label: Label = Label.SUPPORTED,
    perturbation: str | None = None,
) -> LabelledClaim:
    return LabelledClaim(
        claim=Claim(
            id="BA-x",
            text=text,
            claim_type=ClaimType.NUMERIC,
            company="BA",
            metric=metric,
            period=period,
            asserted_value=Decimal(value) if value else None,
        ),
        label=label,
        perturbation=perturbation,
    )


CASH = _lc("BOEING CO reported cash and cash equivalents of $10.9 billion in Q2 fiscal 2024.")
LOSS = _lc(
    "FORD MOTOR CO reported an operating loss of $9.2 million in fiscal 2025.",
    metric=Metric.OPERATING_INCOME,
    period=FY25,
    value="-9.2e6",
)
EPS = _lc(
    "BOEING CO reported basic earnings of -$0.67 per share in Q2 fiscal 2024.",
    metric=Metric.EPS_BASIC,
    value="-0.67",
)
DIRECTION = _lc(
    "BOEING CO's cash and cash equivalents decreased in Q2 fiscal 2024 compared with "
    "Q2 fiscal 2023.",
    value=None,
)


@pytest.mark.parametrize(
    ("lc", "new"),
    [
        (CASH, "Boeing ended Q2 fiscal 2024 holding $10.9bn in cash and cash equivalents."),
        (CASH, "Boeing's cash pile stood at $10,900 million in the second quarter of fiscal 2024."),
        (LOSS, "Ford posted an operating loss of $9.2m for fiscal 2025."),
        (LOSS, "Ford's operating income came in at -$9.2 million in fiscal 2025."),
        (EPS, "Boeing lost $0.67 per share on a basic basis in fiscal 2024's second quarter."),
        (DIRECTION, "Boeing's cash and equivalents fell year over year in Q2 fiscal 2024."),
        (EPS, "BA posted basic EPS of -$0.67 in Q2 fiscal 2024."),
        (
            DIRECTION,
            "Boeing ended Q2 fiscal 2024 with less cash and cash equivalents than it held "
            "a year earlier.",
        ),
    ],
)
def test_faithful_rewrites_pass(lc: LabelledClaim, new: str) -> None:
    assert check_rewrite(lc, new) is None


@pytest.mark.parametrize(
    ("lc", "new", "reason"),
    [
        (CASH, "Boeing had about $11 billion in cash in Q2 fiscal 2024.", "amount_changed"),
        (CASH, "Boeing had $10.9 million in cash in Q2 fiscal 2024.", "amount_changed"),
        (CASH, "Boeing had roughly $10.9 billion in cash in Q2 fiscal 2024.", "hedge_added"),
        (CASH, "Boeing had $10.9 billion in cash in Q2 2024.", "fiscal_dropped"),
        (CASH, "Boeing had $10.9 billion in cash in Q3 fiscal 2024.", "period_changed"),
        (
            CASH,
            "Boeing had $10.9 billion in cash in the third quarter of fiscal 2024.",
            "period_changed",
        ),
        (CASH, "Boeing had $10.9 billion in cash in fiscal 2025's Q2.", "period_changed"),
        (CASH, "Boeing had $10.9 billion in cash, up 5%, in Q2 fiscal 2024.", "number_added"),
        (CASH, "Boeing's cash rose to $10.9 billion in Q2 fiscal 2024.", "direction_added"),
        (
            CASH,
            "Boeing had $10.9 billion in cash in the first half of fiscal 2024.",
            "period_changed",
        ),
        (CASH, "Boeing booked $10.9 billion in revenue in Q2 fiscal 2024.", "metric_missing"),
        (CASH, "Airbus had $10.9 billion in cash in Q2 fiscal 2024.", "company_missing"),
        (CASH, "Boeing did not have $10.9 billion in cash in Q2 fiscal 2024.", "negation_added"),
        (LOSS, "Ford posted operating income of $9.2 million in fiscal 2025.", "amount_changed"),
        (EPS, "Boeing lost $0.67 per diluted share in Q2 fiscal 2024.", "eps_basis_changed"),
        (EPS, "Boeing lost $0.67 per share in Q2 fiscal 2024.", "eps_basis_changed"),
        (DIRECTION, "Boeing's cash rose year over year in Q2 fiscal 2024.", "direction_changed"),
        (DIRECTION, "Boeing's cash fell in Q2 fiscal 2024.", "comparison_dropped"),
        (DIRECTION, "Boeing's cash fell from Q2 fiscal 2023 to Q2 fiscal 2024.", "period_changed"),
        (CASH, "", "empty"),
        (
            DIRECTION,
            "Boeing ended Q2 fiscal 2024 with more cash than it held a year earlier.",
            "direction_changed",
        ),
    ],
)
def test_label_changing_rewrites_are_rejected(lc: LabelledClaim, new: str, reason: str) -> None:
    assert check_rewrite(lc, new) == reason


def test_paraphrase_keeps_gold_and_reports_rejects() -> None:
    good = '{"text": "Boeing held $10.9bn in cash and cash equivalents in Q2 fiscal 2024."}'
    bad = '{"text": "Boeing held about $11bn in cash in Q2 fiscal 2024."}'
    llm = QueuedLLM([good, bad])
    refuted = CASH.model_copy(
        update={
            "claim": CASH.claim.model_copy(update={"id": "BA-y"}),
            "label": Label.REFUTED,
            "perturbation": "small",
        }
    )
    kept, rejected = paraphrase_claims([CASH, refuted], llm, seed=1)

    assert [k.claim.id for k in kept] == ["BA-x"]
    assert kept[0].claim.text.startswith("Boeing held $10.9bn")
    assert kept[0].label is Label.SUPPORTED and kept[0].claim.metric is Metric.CASH
    assert rejected == [{"id": "BA-y", "reason": "amount_changed", "text": bad[10:-2]}]
    # the claim goes in as data, never as the system prompt, and with the ticker
    assert CASH.claim.text in llm.calls[0][-1].content and "BA" in llm.calls[0][-1].content


def test_paraphrase_style_is_seeded() -> None:
    reply = '{"text": "Boeing held $10.9bn in cash and cash equivalents in Q2 fiscal 2024."}'
    a, b = QueuedLLM([reply]), QueuedLLM([reply])
    paraphrase_claims([CASH], a, seed=7)
    paraphrase_claims([CASH], b, seed=7)
    assert a.calls == b.calls


def test_invalid_llm_output_is_a_reject_not_a_crash() -> None:
    from filingcheck.domain.errors import LLMOutputInvalidError

    llm = QueuedLLM([LLMOutputInvalidError("bad json")])
    kept, rejected = paraphrase_claims([CASH], llm, seed=1)
    assert kept == [] and rejected[0]["reason"] == "llm_output_invalid"


def test_apostrophes_in_company_names_are_ignored() -> None:
    mcd = _lc(
        "MCDONALDS CORP reported operating income of $3.3 billion in Q2 fiscal 2024.",
        metric=Metric.OPERATING_INCOME,
        value="3.3e9",
    )
    new = "McDonald's posted operating income of $3.3 billion in Q2 fiscal 2024."
    assert (
        check_rewrite(
            mcd.model_copy(update={"claim": mcd.claim.model_copy(update={"company": "MCD"})}), new
        )
        is None
    )
