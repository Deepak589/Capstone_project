import json
from datetime import date
from pathlib import Path

import pytest

from filingcheck.domain.errors import LLMError
from filingcheck.domain.models import (
    Claim,
    ClaimType,
    FiscalPeriod,
    Label,
    LabelledClaim,
    Metric,
    Period,
    Prediction,
)
from filingcheck.eval.runner import run_eval, save_result

S, R, N = Label.SUPPORTED, Label.REFUTED, Label.NOT_ENOUGH_INFO


def _lc(cid: str, label: Label, end: date, perturbation: str | None = None) -> LabelledClaim:
    claim = Claim(
        id=cid,
        text=f"claim {cid}",
        claim_type=ClaimType.NUMERIC,
        company="AAPL",
        metric=Metric.REVENUE,
        period=Period(fiscal_year=end.year, fiscal_period=FiscalPeriod.FY, end=end),
    )
    return LabelledClaim(claim=claim, label=label, perturbation=perturbation)


class _AlwaysSupported:
    name = "always_supported"

    def __init__(self) -> None:
        self.seen: list[Claim] = []

    def verify(self, claim: Claim) -> Prediction:
        self.seen.append(claim)
        return Prediction(
            claim_id=claim.id, label=S, confidence=1.0, input_tokens=10, output_tokens=2
        )


class _Failing:
    name = "failing"

    def verify(self, claim: Claim) -> Prediction:
        raise LLMError("down", retryable=True)


TEST_SET = [
    _lc("a", S, date(2023, 12, 31)),
    _lc("b", R, date(2023, 12, 31), "number"),
    _lc("c", N, date(2026, 12, 31), "unreported_period"),
    _lc("d", R, date(2026, 3, 31), "small"),
]


def test_verifier_only_sees_blinded_claims() -> None:
    v = _AlwaysSupported()
    run_eval(TEST_SET, v)
    assert all(c.metric is None and c.period is None and c.company is None for c in v.seen)


def test_result_has_headline_metrics_with_intervals_and_per_perturbation_accuracy() -> None:
    res = run_eval(TEST_SET, _AlwaysSupported())
    assert res["n"] == 4
    assert res["false_supported_rate"]["value"] == 1.0
    assert set(res["false_supported_rate"]) == {"value", "ci95"}
    assert set(res["macro_f1"]) == {"value", "ci95"}
    assert res["by_perturbation"]["true"] == {"n": 1, "accuracy": 1.0}
    assert res["by_perturbation"]["number"]["accuracy"] == 0.0
    assert res["usage"] == {"input_tokens": 40, "output_tokens": 8, "errors": 0, "cache_hits": 0}


def test_result_is_split_at_the_llm_training_cutoff() -> None:
    res = run_eval(TEST_SET, _AlwaysSupported(), cutoff=date(2025, 6, 30))
    assert res["by_cutoff"]["before"]["n"] == 2
    assert res["by_cutoff"]["after"]["n"] == 2
    assert res["by_cutoff"]["after"]["false_supported_rate"] == 1.0


def test_no_cutoff_means_no_split() -> None:
    assert run_eval(TEST_SET, _AlwaysSupported())["by_cutoff"] is None


def test_verifier_errors_count_as_abstentions_and_are_reported() -> None:
    res = run_eval(TEST_SET, _Failing())
    assert res["usage"]["errors"] == 4
    assert res["false_supported_rate"]["value"] == 0.0
    assert all(p["label"] == "not_enough_info" for p in res["predictions"])


def test_save_result_writes_dated_file_and_never_overwrites(tmp_path: Path) -> None:
    res = {"n": 1}
    first = save_result(res, tmp_path, "plain_llm", today=date(2026, 11, 3))
    second = save_result(res, tmp_path, "plain_llm", today=date(2026, 11, 3))
    assert first.name == "2026-11-03_plain_llm.json"
    assert second != first and first.exists() and second.exists()
    assert json.loads(first.read_text()) == res


def test_save_result_rejects_names_that_escape_the_results_dir(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        save_result({}, tmp_path, "../x", today=date(2026, 11, 3))
