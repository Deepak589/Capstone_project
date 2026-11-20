"""Where did a wrong prediction go wrong? One bucket per claim, so a miss can be traced to
the stage that lost it (the failure taxonomy in CLAUDE.md).

- correct: the label matches gold
- error: the verifier failed and abstained
- answered_wrong: said Supported/Refuted when gold says otherwise (the costly one)
- retrieval_miss: abstained on a claim whose gold evidence was never retrieved
- refused_on_hit: abstained although the gold evidence WAS retrieved (grader, guards or the
  agent threw it away)
- abstained: abstained on a claim whose gold evidence is XBRL, so there is no passage to find

A passage counts as retrieved when it is from the evidence's filing and contains the quote
(whitespace and case ignored), the same rule as `eval/retrieval.py`.
"""

from __future__ import annotations

from filingcheck.domain.models import CitationKind, Label, LabelledClaim, Prediction
from filingcheck.eval.retrieval import _norm

BUCKETS = (
    "correct",
    "error",
    "answered_wrong",
    "retrieval_miss",
    "refused_on_hit",
    "abstained",
)


def attribute(gold: LabelledClaim, pred: Prediction) -> str:
    if pred.error is not None:
        return "error"
    if pred.label is gold.label:
        return "correct"
    if pred.label is not Label.NOT_ENOUGH_INFO:
        return "answered_wrong"
    spans = [
        (c.accession, _norm(c.text_span or ""))
        for c in gold.evidence
        if c.kind is CitationKind.FILING
    ]
    if not spans:
        return "abstained"
    hit = any(
        s.accession == acc and span in _norm(s.text) for s in pred.seen for acc, span in spans
    )
    return "refused_on_hit" if hit else "retrieval_miss"
