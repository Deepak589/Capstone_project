"""Eval runner: one verifier over one labelled test set, scored with `eval/metrics.py`.

Verifiers see `blind(claim)` only. A verifier error counts as an abstention (Not Enough Info),
which is what the product would do, and is counted in `usage.errors` so it can't hide.
"""

from __future__ import annotations

import json
import statistics
import time
from collections import Counter
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

from filingcheck.domain.errors import BudgetExceededError, FilingCheckError
from filingcheck.domain.models import Label, LabelledClaim, Prediction
from filingcheck.domain.ports import Verifier
from filingcheck.eval.attribution import attribute
from filingcheck.eval.metrics import (
    blind,
    bootstrap_ci,
    false_supported_rate,
    macro_f1,
    rate_by_group,
)


def _predict(verifier: Verifier, lc: LabelledClaim) -> Prediction:
    start = time.perf_counter()
    try:
        p = verifier.verify(blind(lc.claim))
    except FilingCheckError as e:
        p = Prediction(
            claim_id=lc.claim.id,
            label=Label.NOT_ENOUGH_INFO,
            confidence=0.0,
            error=type(e).__name__,
        )
    return p.model_copy(update={"latency_s": time.perf_counter() - start})


PROJECT_AFTER = 10  # claims run before the whole run's cost is extrapolated and checked


def _cost(p: Prediction, price: tuple[float, float]) -> float:
    """Dollar cost of one prediction; a cached answer cost nothing."""
    return 0.0 if p.cached else (p.input_tokens * price[0] + p.output_tokens * price[1]) / 1e6


def _scores(gold: Sequence[Label], pred: Sequence[Label]) -> dict[str, Any]:
    return {
        "n": len(gold),
        "false_supported_rate": false_supported_rate(gold, pred),
        "macro_f1": macro_f1(gold, pred),
    }


def run_eval(
    test_set: Sequence[LabelledClaim],
    verifier: Verifier,
    *,
    cutoff: date | None = None,
    price_per_mtok: tuple[float, float] | None = None,
    max_usd: float | None = None,
) -> dict[str, Any]:
    """With `price_per_mtok` the result reports cost. With `max_usd` as well, the run stops
    before the call that would cross the cap, and after PROJECT_AFTER claims it stops if the
    whole run is projected to cost more (the first claims are a rough guide only)."""
    preds: list[Prediction] = []
    spent = 0.0
    for i, lc in enumerate(test_set, start=1):
        if price_per_mtok is not None and max_usd is not None:
            if spent >= max_usd:
                raise BudgetExceededError(f"spent ${spent:.4f} >= cap ${max_usd:.2f}")
            if i == PROJECT_AFTER + 1:
                projected = spent / PROJECT_AFTER * len(test_set)
                if projected > max_usd:
                    raise BudgetExceededError(
                        f"projected ${projected:.2f} for {len(test_set)} claims > cap "
                        f"${max_usd:.2f} (spent ${spent:.4f} on {PROJECT_AFTER})"
                    )
        p = _predict(verifier, lc)
        preds.append(p)
        if price_per_mtok is not None:
            spent += _cost(p, price_per_mtok)
    gold = [lc.label for lc in test_set]
    pred = [p.label for p in preds]
    kinds = [lc.perturbation or "true" for lc in test_set]
    buckets = [attribute(lc, p) for lc, p in zip(test_set, preds, strict=True)]

    by_cutoff = None
    if cutoff is not None:
        # A plain LLM may remember numbers published before its training cutoff.
        early = {
            i
            for i, lc in enumerate(test_set)
            if lc.claim.period is not None and lc.claim.period.end <= cutoff
        }
        before = sorted(early)
        after = [i for i in range(len(test_set)) if i not in early]
        by_cutoff = {
            "cutoff": cutoff.isoformat(),
            "before": _scores([gold[i] for i in before], [pred[i] for i in before]),
            "after": _scores([gold[i] for i in after], [pred[i] for i in after]),
        }

    return {
        "verifier": verifier.name,
        "n": len(test_set),
        "false_supported_rate": {
            "value": false_supported_rate(gold, pred),
            "ci95": bootstrap_ci(gold, pred, false_supported_rate),
        },
        "macro_f1": {"value": macro_f1(gold, pred), "ci95": bootstrap_ci(gold, pred, macro_f1)},
        "by_perturbation": rate_by_group(kinds, gold, pred),
        "by_cutoff": by_cutoff,
        "usage": {
            "input_tokens": sum(p.input_tokens for p in preds),
            "output_tokens": sum(p.output_tokens for p in preds),
            "errors": sum(p.error is not None for p in preds),
            "cache_hits": sum(p.cached for p in preds),
            "cost_usd": spent if price_per_mtok is not None else None,
            "latency_s": {
                "median": round(statistics.median(p.latency_s for p in preds), 3) if preds else 0.0,
                "max": round(max((p.latency_s for p in preds), default=0.0), 3),
            },
        },
        "attribution": dict(Counter(buckets)),
        "predictions": [
            {
                "claim_id": p.claim_id,
                "gold": g.value,
                "label": p.label.value,
                "confidence": p.confidence,
                "perturbation": k,
                "error": p.error,
                "rationale": p.rationale,
                "attribution": b,
                "seen_chunk_ids": [s.chunk_id for s in p.seen],  # texts are not saved
                "steps": p.steps,
                "tool_calls": p.tool_calls,
                "cost_usd": p.cost_usd,
                "latency_s": round(p.latency_s, 3),
            }
            for p, g, k, b in zip(preds, gold, kinds, buckets, strict=True)
        ],
    }


def save_result(result: dict[str, Any], results_dir: Path, name: str, *, today: date) -> Path:
    """Write `<date>_<name>.json`. Old runs are never overwritten: a clash gets `_2`, `_3`..."""
    if not name or Path(name).name != name or name.startswith("."):
        raise ValueError(f"invalid result name: {name!r}")
    results_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{today.isoformat()}_{name}"
    for i in range(1, 1000):
        path = results_dir / (f"{stem}.json" if i == 1 else f"{stem}_{i}.json")
        try:
            with path.open("x") as f:  # "x" fails if the file exists: no overwrite, no race
                json.dump(result, f, indent=2, default=str)
            return path
        except FileExistsError:
            continue
    raise FileExistsError(f"too many results named {stem}")
