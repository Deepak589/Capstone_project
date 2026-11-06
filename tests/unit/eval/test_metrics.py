from datetime import date
from decimal import Decimal

import pytest

from filingcheck.domain.models import Claim, ClaimType, FiscalPeriod, Label, Metric, Period
from filingcheck.eval.metrics import (
    blind,
    bootstrap_ci,
    false_supported_rate,
    macro_f1,
    rate_by_group,
)

S, R, N = Label.SUPPORTED, Label.REFUTED, Label.NOT_ENOUGH_INFO


def test_false_supported_rate_counts_supported_among_claims_that_are_not_true() -> None:
    gold = [S, R, R, N, N]
    pred = [S, S, R, S, N]
    assert false_supported_rate(gold, pred) == pytest.approx(2 / 4)


def test_false_supported_rate_ignores_true_claims_and_handles_none_false() -> None:
    assert false_supported_rate([S, S], [R, N]) == 0.0


def test_macro_f1_is_one_when_perfect_and_averages_over_all_three_labels() -> None:
    assert macro_f1([S, R, N], [S, R, N]) == 1.0
    # S: p=1/2 r=1 f=2/3; R: p=1/2 r=1/2 f=1/2; N: f=0 (gold N predicted wrong)
    assert macro_f1([S, R, R, N], [S, R, S, R]) == pytest.approx((2 / 3 + 1 / 2 + 0) / 3)


def test_macro_f1_label_absent_from_gold_and_pred_is_skipped() -> None:
    assert macro_f1([S, R], [S, R]) == 1.0


def test_lengths_must_match() -> None:
    with pytest.raises(ValueError):
        macro_f1([S], [S, R])


def test_bootstrap_ci_brackets_the_point_estimate_and_is_reproducible() -> None:
    gold = [S, R, N] * 30
    pred = [S, R, S] * 25 + [S, S, N] * 5
    point = false_supported_rate(gold, pred)
    low, high = bootstrap_ci(gold, pred, false_supported_rate, n=500, seed=1)
    assert low <= point <= high
    assert high - low > 0
    assert (low, high) == bootstrap_ci(gold, pred, false_supported_rate, n=500, seed=1)


def test_rate_by_group_reports_accuracy_and_count_per_perturbation() -> None:
    groups = ["true", "small", "small", "scale"]
    gold = [S, R, R, R]
    pred = [S, S, R, R]
    out = rate_by_group(groups, gold, pred)
    assert out == {
        "true": {"n": 1, "accuracy": 1.0},
        "small": {"n": 2, "accuracy": 0.5},
        "scale": {"n": 1, "accuracy": 1.0},
    }


def test_blind_keeps_only_id_text_and_type_so_no_answer_leaks_to_the_verifier() -> None:
    full = Claim(
        id="c1",
        text="Apple reported revenue of $391.0 billion in fiscal 2024.",
        claim_type=ClaimType.NUMERIC,
        company="AAPL",
        metric=Metric.REVENUE,
        period=Period(fiscal_year=2024, fiscal_period=FiscalPeriod.FY, end=date(2024, 9, 28)),
        asserted_value=Decimal("391035000000"),
    )
    b = blind(full)
    assert (b.id, b.text, b.claim_type) == (full.id, full.text, full.claim_type)
    assert b.company is None and b.metric is None and b.period is None
    assert b.asserted_value is None
