"""Eval metrics. Pure functions over gold and predicted labels; no I/O.

The headline is the false-supported rate (business question 1): of the claims that are NOT
true, how many did the system call Supported. Every number should be reported with a
bootstrap interval, because ~40 companies is a small sample and gaps between systems may be noise.
"""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Callable, Sequence

from filingcheck.domain.models import Claim, Label

Metric = Callable[[Sequence[Label], Sequence[Label]], float]


def _check(gold: Sequence[Label], pred: Sequence[Label]) -> None:
    if len(gold) != len(pred):
        raise ValueError(f"gold has {len(gold)} labels, pred has {len(pred)}")


def false_supported_rate(gold: Sequence[Label], pred: Sequence[Label]) -> float:
    """P(pred = Supported | gold is Refuted or Not Enough Info). 0.0 when no such claims."""
    _check(gold, pred)
    pairs = [(g, p) for g, p in zip(gold, pred, strict=True) if g is not Label.SUPPORTED]
    if not pairs:
        return 0.0
    return sum(p is Label.SUPPORTED for _, p in pairs) / len(pairs)


def macro_f1(gold: Sequence[Label], pred: Sequence[Label]) -> float:
    """Unweighted mean F1 over the labels that appear in gold or pred."""
    _check(gold, pred)
    labels = set(gold) | set(pred)
    scores = []
    for label in labels:
        tp = sum(g is label and p is label for g, p in zip(gold, pred, strict=True))
        n_pred = sum(p is label for p in pred)
        n_gold = sum(g is label for g in gold)
        prec = tp / n_pred if n_pred else 0.0
        rec = tp / n_gold if n_gold else 0.0
        scores.append(2 * prec * rec / (prec + rec) if prec + rec else 0.0)
    return sum(scores) / len(scores) if scores else 0.0


def bootstrap_ci(
    gold: Sequence[Label],
    pred: Sequence[Label],
    metric: Metric,
    *,
    n: int = 1000,
    seed: int = 0,
    alpha: float = 0.05,
) -> tuple[float, float]:
    """Percentile bootstrap interval: resample claims with replacement `n` times."""
    _check(gold, pred)
    rng = random.Random(seed)
    size = len(gold)
    stats = []
    for _ in range(n):
        idx = [rng.randrange(size) for _ in range(size)]
        stats.append(metric([gold[i] for i in idx], [pred[i] for i in idx]))
    stats.sort()
    lo = stats[int(alpha / 2 * (n - 1))]
    hi = stats[int((1 - alpha / 2) * (n - 1))]
    return lo, hi


def rate_by_group(
    groups: Sequence[str], gold: Sequence[Label], pred: Sequence[Label]
) -> dict[str, dict[str, float]]:
    """Accuracy and count per group (e.g. perturbation kind), in first-seen order. Shows which
    error types the system misses, which one headline number hides."""
    _check(gold, pred)
    hits: dict[str, list[bool]] = defaultdict(list)
    for grp, g, p in zip(groups, gold, pred, strict=True):
        hits[grp].append(g is p)
    return {k: {"n": len(v), "accuracy": sum(v) / len(v)} for k, v in hits.items()}


def blind(claim: Claim) -> Claim:
    """What a verifier may see in an eval: id, text and type only. Test-set claims carry the
    gold metric, period and value; passing them through would skip claim extraction and make
    the full system look better than it is against the text-only baselines."""
    return Claim(id=claim.id, text=claim.text, claim_type=claim.claim_type)
