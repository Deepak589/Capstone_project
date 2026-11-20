from datetime import date

import pytest

from filingcheck.domain.models import (
    Citation,
    CitationKind,
    Claim,
    ClaimType,
    Company,
    FiscalPeriod,
    Label,
    LabelledClaim,
    Period,
)
from filingcheck.domain.retrieval import (
    Chunk,
    ChunkMetadata,
    RetrievalFilter,
    RetrievedChunk,
    Section,
)
from filingcheck.eval.retrieval import evidence_rank, run_retrieval_eval

APPLE = Company(cik="320193", ticker="AAPL", name="Apple Inc.")
EVIDENCE = "Substantially all hardware is made by partners in Asia."


def _hit(text: str, accession: str = "acc-1") -> RetrievedChunk:
    meta = ChunkMetadata(
        cik=APPLE.cik, form="10-K", accession=accession, filed=date(2025, 10, 31),
        fiscal_year=2025, fiscal_period=FiscalPeriod.FY, period_end=date(2025, 9, 27),
        section=Section.RISK_FACTORS, chunk_index=0,
    )  # fmt: skip
    return RetrievedChunk(chunk=Chunk(id=text, text=text, metadata=meta), score=1.0)


def _gold(cid: str, label: Label = Label.SUPPORTED) -> LabelledClaim:
    claim = Claim(
        id=cid, text=f"claim {cid}", claim_type=ClaimType.QUALITATIVE, company="AAPL",
        period=Period(fiscal_year=2025, fiscal_period=FiscalPeriod.FY, end=date(2025, 9, 27)),
    )  # fmt: skip
    ev = Citation(
        kind=CitationKind.FILING, accession="acc-1", section="risk_factors", text_span=EVIDENCE
    )
    return LabelledClaim(claim=claim, label=label, evidence=(ev,))


def test_evidence_rank_needs_same_filing_and_the_quote_inside_the_chunk() -> None:
    ev = _gold("x").evidence[0]
    hits = [
        _hit("unrelated"),
        _hit("Older: " + EVIDENCE, accession="acc-0"),  # same words, wrong filing
        _hit("Intro.  SUBSTANTIALLY all hardware is made by partners in Asia. More."),
    ]
    assert evidence_rank(hits, ev) == 3
    assert evidence_rank(hits[:2], ev) is None


class _Retriever:
    def __init__(self, ranks: dict[str, int]) -> None:
        self.ranks = ranks  # claim text -> 1-based rank of the evidence (0 = missing)
        self.filters: list[RetrievalFilter] = []

    def search(self, query: str, filt: RetrievalFilter, k: int = 8) -> list[RetrievedChunk]:
        self.filters.append(filt)
        hits = [_hit(f"filler {i}") for i in range(k)]
        r = self.ranks[query]
        if r:
            hits[r - 1] = _hit(EVIDENCE)
        return hits


class _Resolver:
    def resolve(self, q: str) -> Company | None:
        return APPLE if q == "AAPL" else None


def test_recall_and_mrr_in_product_mode_use_company_period_and_as_of() -> None:
    gold = [_gold("a"), _gold("b"), _gold("c", Label.REFUTED)]
    retriever = _Retriever({"claim a": 1, "claim b": 3, "claim c": 0})
    res = run_retrieval_eval(
        gold, retriever, _Resolver(), mode="product", k=5, as_of=date(2026, 11, 3)
    )
    assert res["n"] == 3
    assert res["recall_at"] == {"1": pytest.approx(1 / 3), "3": pytest.approx(2 / 3),
                                "5": pytest.approx(2 / 3)}  # fmt: skip
    assert res["mrr"] == pytest.approx((1 + 1 / 3 + 0) / 3)
    assert res["missed"] == ["c"]
    f = retriever.filters[0]
    assert f.ciks == ("0000320193",) and f.fiscal_years == (2025, 2024)
    assert f.as_of == date(2026, 11, 3)


def test_plain_mode_searches_all_companies() -> None:
    retriever = _Retriever({"claim a": 2})
    res = run_retrieval_eval(
        [_gold("a")], retriever, _Resolver(), mode="plain", k=5, as_of=date(2026, 11, 3)
    )
    assert retriever.filters[0] == RetrievalFilter(any_company=True, as_of=date(2026, 11, 3))
    assert res["recall_at"]["1"] == 0 and res["recall_at"]["3"] == 1


def test_unresolved_company_counts_as_a_miss_in_product_mode() -> None:
    claim = _gold("a").claim.model_copy(update={"company": "ZZZZ"})
    gold = [_gold("a").model_copy(update={"claim": claim})]
    res = run_retrieval_eval(gold, _Retriever({}), _Resolver(), mode="product", k=5, as_of=None)
    assert res["missed"] == ["a"] and res["mrr"] == 0
