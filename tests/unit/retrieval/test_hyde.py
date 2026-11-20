from datetime import date

from filingcheck.domain.errors import LLMError
from filingcheck.domain.models import FiscalPeriod
from filingcheck.domain.ports import Retriever
from filingcheck.domain.retrieval import (
    Chunk,
    ChunkMetadata,
    RetrievalFilter,
    RetrievedChunk,
    Section,
)
from filingcheck.retrieval.search.hyde import HydeRetriever
from tests.fakes import QueuedLLM


def _hit(cid: str) -> RetrievedChunk:
    meta = ChunkMetadata(
        cik="0000320193",
        form="10-K",
        accession=f"a-{cid}",
        filed=date(2024, 11, 1),
        fiscal_year=2024,
        fiscal_period=FiscalPeriod.FY,
        period_end=date(2024, 9, 28),
        section=Section.MDNA,
        chunk_index=0,
    )
    return RetrievedChunk(chunk=Chunk(id=cid, text=cid, metadata=meta), score=0.0)


class _ByQuery:
    """Returns a fixed ranked list per query string; records every call."""

    def __init__(self, table: dict[str, list[str]]) -> None:
        self.table = table
        self.calls: list[tuple[str, int]] = []

    def search(self, query: str, filt: RetrievalFilter, k: int = 8) -> list[RetrievedChunk]:
        self.calls.append((query, k))
        return [_hit(c) for c in self.table.get(query, [])][:k]


FILT = RetrievalFilter(ciks=("0000320193",))


def test_fuses_claim_and_hypothetical_passage_with_rrf() -> None:
    inner = _ByQuery({"claim": ["a", "b"], "passage": ["c", "b"]})
    llm = QueuedLLM(["passage"])
    r = HydeRetriever(inner, llm, candidates=30)
    assert isinstance(r, Retriever)
    hits = r.search("claim", FILT, k=3)
    # b is in both lists, so it ranks first; a (claim rank 1) beats c (passage rank 1) on a tie
    assert [h.chunk.id for h in hits] == ["b", "a", "c"]
    assert [c[0] for c in inner.calls] == ["claim", "passage"]
    assert all(c[1] == 30 for c in inner.calls)


def test_returns_only_k() -> None:
    inner = _ByQuery({"claim": ["a", "b"], "passage": ["c", "d"]})
    assert len(HydeRetriever(inner, QueuedLLM(["passage"])).search("claim", FILT, k=2)) == 2


def test_llm_failure_falls_back_to_the_claim_alone() -> None:
    inner = _ByQuery({"claim": ["a", "b"]})
    hits = HydeRetriever(inner, QueuedLLM([LLMError("down")])).search("claim", FILT, k=2)
    assert [h.chunk.id for h in hits] == ["a", "b"]
    assert [c[0] for c in inner.calls] == ["claim"]


def test_empty_passage_falls_back_to_the_claim_alone() -> None:
    inner = _ByQuery({"claim": ["a"]})
    hits = HydeRetriever(inner, QueuedLLM(["  "])).search("claim", FILT, k=2)
    assert [h.chunk.id for h in hits] == ["a"]
    assert len(inner.calls) == 1


def test_claim_goes_to_the_llm_as_data_and_the_passage_is_never_returned_as_evidence() -> None:
    inner = _ByQuery({"claim": ["a"], "invented text": []})
    llm = QueuedLLM(["invented text"])
    hits = HydeRetriever(inner, llm).search("claim", FILT, k=2)
    assert [h.chunk.text for h in hits] == ["a"]
    system, user = llm.calls[0]
    assert system.role == "system" and "untrusted" in system.content.lower()
    assert "claim" in user.content
