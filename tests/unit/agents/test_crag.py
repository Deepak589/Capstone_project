import json
from datetime import date

from filingcheck.agents.crag import CragVerifier
from filingcheck.domain.models import (
    CitationKind,
    Claim,
    ClaimType,
    FiscalPeriod,
    Label,
    Period,
    Prediction,
)
from filingcheck.domain.ports import Verifier
from tests.fakes import QueuedLLM
from tests.unit.agents.test_claim_agent import QUOTE, SUPPORTS, _check, _Numeric
from tests.unit.tools.test_filing_tools import _chunk, _tools

CLAIM = Claim(
    id="c1",
    text="Apple says it relies on suppliers in Asia.",
    claim_type=ClaimType.QUALITATIVE,
    company="AAPL",
    period=Period(fiscal_year=2025, fiscal_period=FiscalPeriod.FY, end=date(2025, 9, 27)),
)


def _grades(*g: str) -> str:
    return json.dumps({"grades": list(g)})


def _answer(**kw: object) -> str:
    base = {
        "label": "supported",
        "confidence": 0.9,
        "citations": [{"chunk_id": "acc:v1:3", "quote": QUOTE}],
        "rationale": "stated in risk factors",
    }
    return json.dumps(base | kw)


REWRITE = json.dumps({"query": "dependence on manufacturers in Asia"})


def _crag(replies: list[str], numeric: _Numeric | None = None, max_cost: float = 1.0):
    tools, retriever = _tools([_chunk(i) for i in range(5)])
    llm = QueuedLLM(replies)
    v = CragVerifier(
        llm, numeric or _Numeric(Label.NOT_ENOUGH_INFO, "metric_unknown"), tools,
        min_quote_chars=5, price_per_mtok=(0.1, 0.5), max_cost_usd=max_cost,
    )  # fmt: skip
    return v, llm, retriever


def test_decided_numeric_verdict_skips_retrieval() -> None:
    v, llm, retriever = _crag([], numeric=_Numeric(Label.REFUTED, "claimed 1 vs filed 2"))
    assert isinstance(v, Verifier) and v.name == "filingcheck_crag"
    assert v.verify(CLAIM).label is Label.REFUTED
    assert llm.calls == [] and retriever.calls == []


BLIND = Claim(id="c1", text=CLAIM.text, claim_type=ClaimType.QUALITATIVE)
SCOPE = json.dumps({"ticker": "AAPL", "fiscal_year": 2025, "fiscal_period": "FY"})
NO_SCOPE = json.dumps({"ticker": None, "fiscal_year": None, "fiscal_period": None})


def test_blind_claim_is_scoped_from_its_text_with_one_call() -> None:
    v, llm, retriever = _crag([SCOPE, _grades("correct"), _answer(), SUPPORTS])
    p = v.verify(BLIND)
    assert p.label is Label.SUPPORTED and len(llm.calls) == 4
    assert BLIND.text in llm.calls[0][-1].content
    ((_, filt, _),) = retriever.calls
    assert filt.fiscal_years == (2025, 2024) and filt.fiscal_periods == (FiscalPeriod.FY,)


def test_text_that_names_no_company_or_period_abstains_without_searching() -> None:
    v, llm, retriever = _crag([NO_SCOPE])
    p = v.verify(BLIND)
    assert (p.label, p.rationale) == (Label.NOT_ENOUGH_INFO, "claim_unscoped")
    assert len(llm.calls) == 1 and retriever.calls == []


def test_relevant_passage_goes_to_one_verdict_with_a_checked_citation() -> None:
    v, llm, retriever = _crag([_grades("correct"), _answer(), SUPPORTS])
    p = v.verify(CLAIM)
    assert (p.label, p.confidence) == (Label.SUPPORTED, 0.9)
    (cite,) = p.citations
    assert (cite.kind, cite.accession, cite.text_span) == (CitationKind.FILING, "acc", QUOTE)
    # one search, scoped by the claim's own company and period; the year before is allowed too
    ((query, filt, _),) = retriever.calls
    assert query == CLAIM.text
    assert filt.fiscal_years == (2025, 2024) and filt.fiscal_periods == (FiscalPeriod.FY,)
    # grade + verdict + quote check, all metered with the numeric extraction
    assert len(llm.calls) == 3
    assert (p.input_tokens, p.output_tokens) == (10 + 7 * 3, 2 + 3 * 3)
    # only graded-relevant passages reach the verdict call
    assert "text 3" in llm.calls[1][-1].content


def test_nothing_relevant_rewrites_the_query_once_then_retrieves_again() -> None:
    v, llm, retriever = _crag(
        [_grades("incorrect"), REWRITE, _grades("ambiguous"), _answer(), SUPPORTS]
    )
    p = v.verify(CLAIM)
    assert p.label is Label.SUPPORTED
    assert [q for q, _, _ in retriever.calls] == [CLAIM.text, "dependence on manufacturers in Asia"]
    # the corrective retry never relaxes a hard filter
    assert retriever.calls[0][1] == retriever.calls[1][1]


def test_still_nothing_relevant_after_the_retry_abstains_and_never_answers() -> None:
    v, llm, retriever = _crag([_grades("incorrect"), REWRITE, _grades("incorrect")])
    p = v.verify(CLAIM)
    assert (p.label, p.rationale) == (Label.NOT_ENOUGH_INFO, "no_relevant_passage")
    assert len(retriever.calls) == 2 and len(llm.calls) == 3
    assert p.seen  # what was retrieved stays visible to the eval


def test_grader_that_skips_a_passage_drops_it() -> None:
    v, _, retriever = _crag([_grades(), REWRITE, _grades()])
    assert v.verify(CLAIM).rationale == "no_relevant_passage"


def test_made_up_quote_is_still_rejected_by_the_guard() -> None:
    bad = _answer(citations=[{"chunk_id": "acc:v1:3", "quote": "Apple relies on Asia"}])
    p = _crag([_grades("correct"), bad])[0].verify(CLAIM)
    assert (p.label, p.rationale) == (Label.NOT_ENOUGH_INFO, "no_valid_citation")


def test_quote_that_does_not_back_the_label_is_rejected() -> None:
    p = _crag([_grades("correct"), _answer(), _check("neither")])[0].verify(CLAIM)
    assert (p.label, p.rationale) == (Label.NOT_ENOUGH_INFO, "quote_does_not_back_label")


def test_spend_cap_stops_before_the_next_call() -> None:
    v, llm, _ = _crag([], max_cost=0.0)
    p = v.verify(CLAIM)
    assert (p.label, p.rationale) == (Label.NOT_ENOUGH_INFO, "spend_cap")
    assert llm.calls == []


def test_prediction_type() -> None:
    assert isinstance(_crag([_grades("correct"), _answer(), SUPPORTS])[0].verify(CLAIM), Prediction)


def test_company_the_resolver_does_not_know_abstains() -> None:
    p = _crag([])[0].verify(CLAIM.model_copy(update={"company": "ZZZZ"}))
    assert (p.label, p.rationale) == (Label.NOT_ENOUGH_INFO, "tool_input_error")
