"""Decorator: rerank any `Retriever`'s wider candidate set with a cross-encoder.

Same interface in and out, so the ablation switches it off by not wrapping. Year/section
boosts are re-applied on the reranker's scores (its scores replace the fused ones).
"""

from __future__ import annotations

from filingcheck.domain.ports import Reranker, Retriever
from filingcheck.domain.retrieval import RetrievalFilter, RetrievedChunk, boosted


class RerankingRetriever:
    def __init__(self, inner: Retriever, reranker: Reranker, *, candidates: int = 50) -> None:
        self._inner = inner
        self._reranker = reranker
        self._candidates = candidates

    def search(self, query: str, filt: RetrievalFilter, k: int = 8) -> list[RetrievedChunk]:
        hits = self._inner.search(query, filt, max(k, self._candidates))
        if not hits:
            return []
        scores = self._reranker.score(query, [h.chunk.text for h in hits])
        out = [
            RetrievedChunk(chunk=h.chunk, score=boosted(s, h.chunk.metadata, filt))
            for h, s in zip(hits, scores, strict=True)
        ]
        out.sort(key=lambda h: h.score, reverse=True)
        return out[:k]
