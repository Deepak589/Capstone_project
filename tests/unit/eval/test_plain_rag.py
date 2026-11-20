import json
from datetime import date

from filingcheck.domain.errors import LLMOutputInvalidError
from filingcheck.domain.models import CitationKind, Claim, ClaimType, FiscalPeriod, Label
from filingcheck.domain.ports import Verifier
from filingcheck.domain.retrieval import (
    Chunk,
    ChunkMetadata,
    RetrievalFilter,
    RetrievedChunk,
    Section,
)
from filingcheck.eval.baselines import PlainRAGVerifier
from tests.fakes import QueuedLLM

CLAIM = Claim(id="c1", text="Apple relies on partners in Asia.", claim_type=ClaimType.QUALITATIVE)
TEXT = "The Company relies on outsourcing partners located primarily in Asia. Other text."


def _hit(text: str = TEXT, accession: str = "acc-1") -> RetrievedChunk:
    meta = ChunkMetadata(
        cik="0000320193",
        ticker="AAPL",
        form="10-K",
        accession=accession,
        filed=date(2025, 10, 31),
        fiscal_year=2025,
        fiscal_period=FiscalPeriod.FY,
        period_end=date(2025, 9, 27),
        section=Section.RISK_FACTORS,
        section_title="Item 1A. Risk Factors",
        chunk_index=0,
    )
    return RetrievedChunk(chunk=Chunk(id=f"{accession}:v1:0", text=text, metadata=meta), score=1.0)


class _Retriever:
    def __init__(self, hits: list[RetrievedChunk]) -> None:
        self.hits = hits
        self.calls: list[tuple[str, RetrievalFilter, int]] = []

    def search(self, query: str, filt: RetrievalFilter, k: int = 8) -> list[RetrievedChunk]:
        self.calls.append((query, filt, k))
        return self.hits


def _answer(**kw: object) -> str:
    base = {"label": "supported", "confidence": 0.9, "passage": 1, "quote": "", "rationale": ""}
    return json.dumps({**base, **kw})


def _verify(hits: list[RetrievedChunk], reply: str | Exception):
    llm, retriever = QueuedLLM([reply]), _Retriever(hits)
    v = PlainRAGVerifier(llm, retriever, as_of=date(2026, 11, 3), k=5)
    return v.verify(CLAIM), llm, retriever


def test_searches_all_companies_up_to_as_of_and_cites_the_passage() -> None:
    quote = "The Company relies on outsourcing partners located primarily in Asia."
    p, llm, retriever = _verify([_hit()], _answer(quote=quote))
    assert isinstance(PlainRAGVerifier(llm, retriever, as_of=None), Verifier)
    ((query, filt, k),) = retriever.calls
    assert (query, k) == (CLAIM.text, 5)
    assert filt == RetrievalFilter(any_company=True, as_of=date(2026, 11, 3))
    assert p.label is Label.SUPPORTED and p.confidence == 0.9
    (cite,) = p.citations
    assert (cite.kind, cite.accession, cite.section, cite.text_span) == (
        CitationKind.FILING,
        "acc-1",
        "risk_factors",
        quote,
    )
    # passages and claim go in the user turn, marked as data
    user = llm.calls[0][1].content
    assert '<passage id="1"' in user and TEXT in user and CLAIM.text in user
    assert TEXT not in llm.calls[0][0].content


def test_no_hits_abstains_without_calling_the_llm() -> None:
    p, llm, _ = _verify([], _answer())
    assert p.label is Label.NOT_ENOUGH_INFO and llm.calls == []


def test_answer_without_a_valid_passage_has_no_citation() -> None:
    # a baseline may answer without evidence; the eval counts that, it isn't blocked here
    for reply in (_answer(passage=None), _answer(passage=7), _answer(quote="")):
        p, _, _ = _verify([_hit()], reply)
        assert p.label is Label.SUPPORTED and p.citations == ()


def test_invalid_llm_output_abstains() -> None:
    p, _, _ = _verify([_hit()], LLMOutputInvalidError("bad"))
    assert p.label is Label.NOT_ENOUGH_INFO and p.error == "LLMOutputInvalidError"


def test_prediction_records_the_retrieved_passages_for_failure_attribution() -> None:
    p, _, _ = _verify([_hit()], _answer())
    assert [(s.accession, s.chunk_id, s.text) for s in p.seen] == [("acc-1", "acc-1:v1:0", TEXT)]
    # an abstention keeps what was retrieved: that is how a retrieval miss is told from a
    # wrong abstention
    q, _, _ = _verify([_hit()], _answer(label="not_enough_info", passage=None))
    assert len(q.seen) == 1
