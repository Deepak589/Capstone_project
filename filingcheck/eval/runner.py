"""Eval runner: one verifier over one labelled test set, scored with `eval/metrics.py`.

Verifiers see `blind(claim)` only. A verifier error counts as an abstention (Not Enough Info),
which is what the product would do, and is counted in `usage.errors` so it can't hide.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

from filingcheck.domain.errors import FilingCheckError
from filingcheck.domain.models import Label, LabelledClaim, Prediction
from filingcheck.domain.ports import Verifier
from filingcheck.eval.metrics import (
    blind,
    bootstrap_ci,
    false_supported_rate,
    macro_f1,
    rate_by_group,
)


def _predict(verifier: Verifier, lc: LabelledClaim) -> Prediction:
    try:
        return verifier.verify(blind(lc.claim))
    except FilingCheckError as e:
        return Prediction(
            claim_id=lc.claim.id,
            label=Label.NOT_ENOUGH_INFO,
            confidence=0.0,
            error=type(e).__name__,
        )


def _scores(gold: Sequence[Label], pred: Sequence[Label]) -> dict[str, Any]:
    return {
        "n": len(gold),
        "false_supported_rate": false_supported_rate(gold, pred),
        "macro_f1": macro_f1(gold, pred),
    }


def run_eval(
    test_set: Sequence[LabelledClaim], verifier: Verifier, *, cutoff: date | None = None
) -> dict[str, Any]:
    preds = [_predict(verifier, lc) for lc in test_set]
    gold = [lc.label for lc in test_set]
    pred = [p.label for p in preds]
    kinds = [lc.perturbation or "true" for lc in test_set]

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
        },
        "predictions": [
            {
                "claim_id": p.claim_id,
                "gold": g.value,
                "label": p.label.value,
                "confidence": p.confidence,
                "perturbation": k,
                "error": p.error,
                "rationale": p.rationale,
            }
            for p, g, k in zip(preds, gold, kinds, strict=True)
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
