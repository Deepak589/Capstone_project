"""Retrieval eval on the golden set: does search put the evidence passage in the top k?

A hit counts when a retrieved chunk is from the evidence's filing and contains the evidence
quote (whitespace and case ignored). Two modes on the same claims:
- product: company + period filters from the gold claim (an upper bound: claim extraction
  won't always recover them), plus `as_of`
- plain: no company filter, as the plain-RAG baseline searches
The query is the claim text only, as a verifier would see it.
"""

from __future__ import annotations

import re
import time
from collections.abc import Sequence
from datetime import date
from typing import Any, Literal

from filingcheck.domain.models import Citation, LabelledClaim
from filingcheck.domain.ports import CompanyResolver, Retriever
from filingcheck.domain.retrieval import RetrievalFilter, RetrievedChunk, filter_for_claim

CUTOFFS = (1, 3)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def evidence_rank(hits: Sequence[RetrievedChunk], evidence: Citation) -> int | None:
    span = _norm(evidence.text_span or "")
    for rank, h in enumerate(hits, start=1):
        if h.chunk.metadata.accession == evidence.accession and span in _norm(h.chunk.text):
            return rank
    return None


def run_retrieval_eval(
    gold: Sequence[LabelledClaim],
    retriever: Retriever,
    resolver: CompanyResolver,
    *,
    mode: Literal["product", "plain"],
    k: int,
    as_of: date | None,
) -> dict[str, Any]:
    ranks: dict[str, int | None] = {}
    latencies: list[float] = []
    for lc in gold:
        filt: RetrievalFilter | None
        if mode == "plain":
            filt = RetrievalFilter(any_company=True, as_of=as_of)
        else:
            company = resolver.resolve(lc.claim.company or "")
            filt = (
                None
                if company is None
                else filter_for_claim(lc.claim, company).model_copy(update={"as_of": as_of})
            )
        if filt is None:
            ranks[lc.claim.id] = None
            continue
        start = time.perf_counter()
        hits = retriever.search(lc.claim.text, filt, k)
        latencies.append(time.perf_counter() - start)
        ranks[lc.claim.id] = evidence_rank(hits, lc.evidence[0])

    n = len(gold)
    found = [r for r in ranks.values() if r is not None]
    return {
        "mode": mode,
        "k": k,
        "n": n,
        "recall_at": {str(c): sum(r <= c for r in found) / n for c in (*CUTOFFS, k)},
        "mrr": sum(1 / r for r in found) / n,
        "latency_s_mean": sum(latencies) / len(latencies) if latencies else None,
        "missed": [cid for cid, r in ranks.items() if r is None],
        "ranks": ranks,
    }
