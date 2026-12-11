import json
from datetime import date
from pathlib import Path

import pytest

from filingcheck.domain.errors import BudgetExceededError, LLMError
from filingcheck.domain.models import (
    Claim,
    ClaimType,
    FiscalPeriod,
    Label,
    LabelledClaim,
    Metric,
    Period,
    Prediction,
    SeenChunk,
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
    assert res["usage"] == {
        "input_tokens": 40,
        "output_tokens": 8,
        "errors": 0,
        "cache_hits": 0,
        "cost_usd": None,  # no price given
        "latency_s": {"median": pytest.approx(0, abs=0.1), "max": pytest.approx(0, abs=0.1)},
    }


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


def test_run_cost_is_priced_from_tokens_and_cached_calls_are_free() -> None:
    # $1 per token: 12 tokens per claim, 4 claims
    res = run_eval(TEST_SET, _AlwaysSupported(), price_per_mtok=(1e6, 1e6))
    assert res["usage"]["cost_usd"] == 48.0


def test_run_stops_before_the_call_that_would_cross_the_cap() -> None:
    v = _AlwaysSupported()
    with pytest.raises(BudgetExceededError, match="spent"):
        run_eval(TEST_SET, v, price_per_mtok=(1e6, 1e6), max_usd=25.0)
    assert len(v.seen) == 3  # $12, $24, $36: stopped before the fourth


def test_projection_aborts_early_when_the_whole_run_would_cost_too_much() -> None:
    many = [_lc(f"x{i}", S, date(2023, 12, 31)) for i in range(40)]
    v = _AlwaysSupported()
    with pytest.raises(BudgetExceededError, match="projected"):
        # $12 per claim: $120 after 10 claims is under the $200 cap, but 40 claims = $480
        run_eval(many, v, price_per_mtok=(1e6, 1e6), max_usd=200.0)
    assert len(v.seen) == 10


def test_no_cap_means_no_guard() -> None:
    assert run_eval(TEST_SET, _AlwaysSupported(), price_per_mtok=(1e6, 1e6))["n"] == 4


def test_result_attributes_every_claim_and_keeps_chunk_ids_not_texts() -> None:
    class _Seen:
        name = "seen"

        def verify(self, claim: Claim) -> Prediction:
            return Prediction(
                claim_id=claim.id, label=N, confidence=0.0,
                seen=(SeenChunk(accession="a", chunk_id="k1", text="big text"),),
                steps=2, tool_calls=1, cost_usd=0.01,
            )  # fmt: skip

    res = run_eval(TEST_SET, _Seen())
    assert res["attribution"] == {"abstained": 3, "correct": 1}  # a,b,d gold S/R; c gold NEI
    row = res["predictions"][0]
    assert row["attribution"] == "abstained" and row["seen_chunk_ids"] == ["k1"]
    assert (row["steps"], row["tool_calls"], row["cost_usd"]) == (2, 1, 0.01)
    assert "big text" not in json.dumps(res)


class _Slow(_AlwaysSupported):
    name = "slow"

    def verify(self, claim: Claim) -> Prediction:
        import time

        time.sleep(0.02)
        return super().verify(claim)


def test_every_prediction_records_its_latency_and_usage_summarises_it() -> None:
    result = run_eval(TEST_SET, _Slow())
    lat = [p["latency_s"] for p in result["predictions"]]
    assert all(x >= 0.02 for x in lat)
    assert result["usage"]["latency_s"]["median"] >= 0.02
    assert result["usage"]["latency_s"]["max"] == max(lat)
