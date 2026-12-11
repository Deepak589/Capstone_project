from collections.abc import Sequence
from datetime import date

import numpy as np
import pytest

from filingcheck.adapters.embedding.cross_encoder import CrossEncoderReranker
from filingcheck.domain.errors import ExternalServiceError
from filingcheck.domain.models import FiscalPeriod
from filingcheck.domain.ports import Reranker, Retriever
from filingcheck.domain.retrieval import (
    Chunk,
    ChunkMetadata,
    RetrievalFilter,
    RetrievedChunk,
    Section,
)
from filingcheck.retrieval.search.rerank import RerankingRetriever


def _hit(text: str, fy: int = 2024, section: Section = Section.MDNA) -> RetrievedChunk:
    meta = ChunkMetadata(
        cik="0000320193",
        form="10-K",
        accession=f"a-{text}",
        filed=date(2024, 11, 1),
        fiscal_year=fy,
        fiscal_period=FiscalPeriod.FY,
        period_end=date(fy, 9, 28),
        section=section,
        chunk_index=0,
    )
    return RetrievedChunk(chunk=Chunk(id=text, text=text, metadata=meta), score=0.01)


class _Inner:
    def __init__(self, hits: list[RetrievedChunk]) -> None:
        self.hits = hits
        self.k: int | None = None

    def search(self, query: str, filt: RetrievalFilter, k: int = 8) -> list[RetrievedChunk]:
        self.k = k
        return self.hits[:k]


class _ByLength:
    """Scores longer texts higher."""

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        return [len(t) / 100 for t in texts]


FILT = RetrievalFilter(ciks=("0000320193",))


def test_reranks_a_wider_candidate_set_and_returns_k() -> None:
    inner = _Inner([_hit("a"), _hit("ccc"), _hit("bb")])
    r = RerankingRetriever(inner, _ByLength(), candidates=30)
    assert isinstance(r, Retriever)
    hits = r.search("q", FILT, k=2)
    assert inner.k == 30
    assert [h.chunk.id for h in hits] == ["ccc", "bb"]
    assert hits[0].score == pytest.approx(0.03)


def test_year_and_section_boosts_apply_after_reranking() -> None:
    inner = _Inner([_hit("xx", fy=2023), _hit("yy", fy=2024, section=Section.RISK_FACTORS)])
    filt = RetrievalFilter(
        ciks=("0000320193",), prefer_fiscal_year=2024, prefer_sections=(Section.RISK_FACTORS,)
    )
    hits = RerankingRetriever(inner, _ByLength()).search("q", filt, k=2)
    assert [h.chunk.id for h in hits] == ["yy", "xx"]


def test_no_candidates_skips_the_model() -> None:
    class _Boom:
        def score(self, query: str, texts: Sequence[str]) -> list[float]:
            raise AssertionError("must not be called")

    assert RerankingRetriever(_Inner([]), _Boom()).search("q", FILT) == []


class _Model:
    def __init__(self, fail: bool = False) -> None:
        self.pairs: list[tuple[str, str]] = []
        self.fail = fail

    def predict(self, pairs: list[tuple[str, str]], **kw: object) -> np.ndarray:
        if self.fail:
            raise RuntimeError("oom")
        self.pairs = pairs
        return np.array([0.9, 0.1], dtype=np.float32)


def test_cross_encoder_scores_query_passage_pairs() -> None:
    model = _Model()
    rr = CrossEncoderReranker(model=model)
    assert isinstance(rr, Reranker)
    assert rr.score("q", ["a", "b"]) == pytest.approx([0.9, 0.1])
    assert model.pairs == [("q", "a"), ("q", "b")]
    with pytest.raises(ExternalServiceError):
        CrossEncoderReranker(model=_Model(fail=True)).score("q", ["a"])


def test_concurrent_rerank_calls_never_overlap_inside_the_model() -> None:
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    from filingcheck.adapters.embedding.cross_encoder import CrossEncoderReranker

    active, peak, lock = [0], [0], threading.Lock()

    class SlowModel:
        def predict(self, pairs, **kw):  # type: ignore[no-untyped-def]
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.02)
            with lock:
                active[0] -= 1
            return [0.5] * len(pairs)

    r = CrossEncoderReranker(model=SlowModel())
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: r.score("q", ["a"]), range(8)))
    assert peak[0] == 1
