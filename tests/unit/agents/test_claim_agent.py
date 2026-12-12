import json

from filingcheck.agents.claim_agent import ClaimAgent
from filingcheck.domain.models import CitationKind, Claim, ClaimType, Label, Prediction
from filingcheck.domain.ports import Verifier
from tests.fakes import QueuedLLM
from tests.unit.tools.test_filing_tools import _chunk, _tools

CLAIM = Claim(
    id="c1", text="Apple says it relies on suppliers in Asia.", claim_type=ClaimType.QUALITATIVE
)
QUOTE = "text 3"  # the fake retriever always returns chunk acc:v1:3 with text "text 3"


class _Numeric:
    name = "numeric"

    def __init__(self, label: Label, rationale: str) -> None:
        decided = label is not Label.NOT_ENOUGH_INFO
        self.pred = Prediction(
            claim_id="c1", label=label, confidence=1.0 if decided else 0.0,
            rationale=rationale, input_tokens=10, output_tokens=2,
        )  # fmt: skip

    def verify(self, claim: Claim) -> Prediction:
        return self.pred


def _step(action: str, **kw: object) -> str:
    """Tool actions carry their arguments as one JSON string; `answer` has its own fields."""
    if action == "answer":
        return json.dumps({"action": action, **kw})
    return json.dumps({"action": action, "arguments": json.dumps(kw)})


SEARCH = _step("filing_search", ticker="AAPL", query="suppliers Asia", fiscal_years=[2025])
ANSWER = _step(
    "answer", label="supported", confidence=0.9,
    citations=[{"chunk_id": "acc:v1:3", "quote": QUOTE}], rationale="stated in risk factors",
)  # fmt: skip


def _check(relation: str) -> str:
    return json.dumps({"relation": relation})


SUPPORTS = _check("supports")


def _agent(replies: list[str], numeric: _Numeric | None = None, max_steps: int = 6):
    tools, retriever = _tools([_chunk(i) for i in range(5)])
    llm = QueuedLLM(replies)
    agent = ClaimAgent(
        llm, numeric or _Numeric(Label.NOT_ENOUGH_INFO, "metric_unknown"), tools,
        max_steps=max_steps, min_quote_chars=5, price_per_mtok=(0.1, 0.5), max_cost_usd=1.0,
    )  # fmt: skip
    return agent, llm, retriever


def test_decided_numeric_verdict_skips_the_research_loop() -> None:
    agent, llm, _ = _agent([], numeric=_Numeric(Label.REFUTED, "claimed 1 vs filed 2"))
    assert isinstance(agent, Verifier)
    p = agent.verify(CLAIM)
    assert p.label is Label.REFUTED and llm.calls == []


def test_numeric_abstentions_that_text_cannot_fix_stay_abstentions() -> None:
    agent, llm, _ = _agent([], numeric=_Numeric(Label.NOT_ENOUGH_INFO, "ambiguous_precision"))
    assert agent.verify(CLAIM).label is Label.NOT_ENOUGH_INFO and llm.calls == []


def test_research_loop_searches_through_mcp_then_answers_with_a_checked_citation() -> None:
    agent, llm, retriever = _agent([SEARCH, ANSWER, SUPPORTS])
    p = agent.verify(CLAIM)
    assert p.label is Label.SUPPORTED and p.confidence == 0.9
    (cite,) = p.citations
    assert (cite.kind, cite.accession, cite.section, cite.text_span) == (
        CitationKind.FILING, "acc", "risk_factors", QUOTE,
    )  # fmt: skip
    assert len(retriever.calls) == 1
    # tokens: numeric extraction + two agent steps + the quote check
    assert (p.input_tokens, p.output_tokens) == (10 + 7 + 7 + 7, 2 + 3 + 3 + 3)
    # the tool result reached the model as data in the next user turn
    second = llm.calls[1]
    assert second[-1].role == "user" and "acc:v1:3" in second[-1].content
    assert CLAIM.text not in llm.calls[0][0].content  # claim never in the system prompt


def test_quote_not_in_a_seen_passage_is_rejected() -> None:
    made_up = _step(
        "answer", label="supported", confidence=0.9,
        citations=[{"chunk_id": "acc:v1:3", "quote": "Apple relies on Asia"}],
    )  # fmt: skip
    p = _agent([SEARCH, made_up])[0].verify(CLAIM)
    assert (p.label, p.rationale) == (Label.NOT_ENOUGH_INFO, "no_valid_citation")


def test_citing_a_chunk_no_tool_returned_is_rejected() -> None:
    # chunk acc:v1:4 exists in the index but the agent never saw it in this run
    unseen = _step(
        "answer", label="supported", confidence=0.9,
        citations=[{"chunk_id": "acc:v1:4", "quote": "text 4"}],
    )  # fmt: skip
    p = _agent([SEARCH, unseen])[0].verify(CLAIM)
    assert p.rationale == "no_valid_citation"


def test_low_confidence_goes_to_a_human() -> None:
    unsure = json.loads(ANSWER) | {"confidence": 0.4}
    p = _agent([SEARCH, json.dumps(unsure)])[0].verify(CLAIM)
    assert (p.label, p.rationale) == (Label.NOT_ENOUGH_INFO, "low_confidence")


def test_step_cap_abstains() -> None:
    p = _agent([SEARCH, SEARCH, SEARCH], max_steps=3)[0].verify(CLAIM)
    assert (p.label, p.rationale) == (Label.NOT_ENOUGH_INFO, "step_cap")


def test_tool_errors_are_shown_to_the_agent_and_it_can_recover() -> None:
    bad = _step("filing_search", ticker="NOPE", query="x", fiscal_years=[2025])
    agent, llm, _ = _agent([bad, SEARCH, ANSWER, SUPPORTS])
    assert agent.verify(CLAIM).label is Label.SUPPORTED
    assert "unknown company" in llm.calls[1][-1].content


def test_not_enough_info_answer_needs_no_citation() -> None:
    nei = _step("answer", label="not_enough_info", confidence=0.8)
    p = _agent([SEARCH, nei])[0].verify(CLAIM)
    assert p.label is Label.NOT_ENOUGH_INFO and p.citations == ()


def test_invalid_step_output_abstains() -> None:
    from filingcheck.domain.errors import LLMOutputInvalidError

    p = _agent([LLMOutputInvalidError("bad")])[0].verify(CLAIM)  # type: ignore[list-item]
    assert p.label is Label.NOT_ENOUGH_INFO and p.error == "LLMOutputInvalidError"


def _priced_agent(replies: list[str], max_cost_usd: float):
    """$1 per token in and out, so the cap is easy to hit: numeric = 12 tokens, each step = 10."""
    tools, _ = _tools([_chunk(i) for i in range(5)])
    llm = QueuedLLM(replies)
    agent = ClaimAgent(
        llm, _Numeric(Label.NOT_ENOUGH_INFO, "metric_unknown"), tools,
        min_quote_chars=5, price_per_mtok=(1e6, 1e6), max_cost_usd=max_cost_usd,
    )  # fmt: skip
    return agent, llm


def test_spend_cap_stops_before_the_next_call_and_abstains() -> None:
    agent, llm = _priced_agent([SEARCH, SEARCH, SEARCH], max_cost_usd=25)
    p = agent.verify(CLAIM)
    assert (p.label, p.rationale) == (Label.NOT_ENOUGH_INFO, "spend_cap")
    assert len(llm.calls) == 2  # $12 -> $22 -> $32: the third call is never made
    assert p.cost_usd == 32.0 and p.steps == 2


def test_prediction_logs_steps_tool_calls_and_cost() -> None:
    agent, _ = _priced_agent([SEARCH, ANSWER, SUPPORTS], max_cost_usd=1000)
    p = agent.verify(CLAIM)
    assert p.label is Label.SUPPORTED
    assert (p.steps, p.tool_calls, p.cost_usd) == (2, 1, 42.0)  # the quote check adds 10


def test_tokens_spent_inside_tools_count_against_the_cap_and_the_log() -> None:
    from filingcheck.adapters.llm.decorators import MeteredLLM
    from filingcheck.domain.llm import Message, TokenMeter

    meter = TokenMeter()
    hyde = MeteredLLM(QueuedLLM(["p"] * 5), meter)  # 10 tokens per call at $1/token
    tools, retriever = _tools([_chunk(i) for i in range(5)])
    inner_search = retriever.search

    def search_with_hyde(query, filt, k=8):  # type: ignore[no-untyped-def]
        hyde.complete([Message(role="user", content=query)])  # what HydeRetriever does
        return inner_search(query, filt, k)

    retriever.search = search_with_hyde  # type: ignore[method-assign]
    llm = QueuedLLM([SEARCH, SEARCH, SEARCH])
    agent = ClaimAgent(
        llm, _Numeric(Label.NOT_ENOUGH_INFO, "metric_unknown"), tools,
        min_quote_chars=5, price_per_mtok=(1e6, 1e6), max_cost_usd=25, meter=meter,
    )  # fmt: skip
    p = agent.verify(CLAIM)
    # numeric 12 + step 10 = 22, then the tool's HyDE call adds 10 = 32 >= 25: no second step
    assert (p.rationale, len(llm.calls), p.cost_usd) == ("spend_cap", 1, 32.0)
    assert p.input_tokens == 10 + 7 + 7 and p.output_tokens == 2 + 3 + 3

    # the meter resets for the next claim
    llm2 = QueuedLLM([SEARCH, SEARCH, SEARCH])
    agent2 = ClaimAgent(
        llm2, _Numeric(Label.NOT_ENOUGH_INFO, "metric_unknown"), tools,
        min_quote_chars=5, price_per_mtok=(1e6, 1e6), max_cost_usd=25, meter=meter,
    )  # fmt: skip
    assert agent2.verify(CLAIM).cost_usd == 32.0


def test_prediction_lists_every_passage_a_tool_returned_even_when_it_abstains() -> None:
    p = _agent([SEARCH, SEARCH, SEARCH], max_steps=3)[0].verify(CLAIM)
    assert p.rationale == "step_cap"
    assert [(s.accession, s.chunk_id, s.text) for s in p.seen] == [("acc", "acc:v1:3", "text 3")]


def test_step_schema_stays_small_enough_for_the_api() -> None:
    # Live run, 17 Nov: the API answered 400 "Schema is too complex" for 15 nullable fields.
    from filingcheck.agents.claim_agent import AgentStep

    props = AgentStep.model_json_schema()["properties"]
    nullable = [k for k, v in props.items() if "anyOf" in v]
    assert len(nullable) <= 4, nullable


def test_malformed_tool_arguments_go_back_to_the_agent_as_a_tool_error() -> None:
    bad = json.dumps({"action": "filing_search", "arguments": "{not json"})
    agent, llm, retriever = _agent([bad, SEARCH, ANSWER, SUPPORTS])
    assert agent.verify(CLAIM).label is Label.SUPPORTED
    assert "arguments" in llm.calls[1][-1].content and "tool_error" in llm.calls[1][-1].content
    assert len(retriever.calls) == 1  # only the good search ran


def test_unknown_argument_names_are_dropped_not_forwarded() -> None:
    odd = _step("filing_search", ticker="AAPL", query="x", fiscal_years=[2025], evil="1")
    agent, _, retriever = _agent([odd, ANSWER, SUPPORTS])
    agent.verify(CLAIM)
    assert len(retriever.calls) == 1


def test_an_llm_failure_inside_the_graph_reaches_the_caller_as_a_domain_error() -> None:
    # anyio wraps it in an ExceptionGroup; the eval runner only catches FilingCheckError
    import pytest

    from filingcheck.domain.errors import LLMError

    agent, _, _ = _agent([LLMError("API error 400")])  # type: ignore[list-item]
    with pytest.raises(LLMError):
        agent.verify(CLAIM)


# quote-vs-claim check -----------------------------------------------------------------------
# Live run, 17 Nov: 3 of 19 silent claims came back Refuted at 0.8 with a real but unrelated
# quote. The code guards only proved the quote exists, not that it bears on the claim.

REFUTED = json.dumps(
    json.loads(ANSWER) | {"label": "refuted", "rationale": "no passage mentions it"}
)


def test_refuted_on_absence_is_downgraded_when_the_quote_says_nothing_about_the_claim() -> None:
    p = _agent([SEARCH, REFUTED, _check("neither")])[0].verify(CLAIM)
    assert (p.label, p.rationale) == (Label.NOT_ENOUGH_INFO, "quote_does_not_back_label")
    assert p.citations == ()


def test_supported_with_an_unrelated_quote_is_downgraded() -> None:
    p = _agent([SEARCH, ANSWER, _check("neither")])[0].verify(CLAIM)
    assert (p.label, p.rationale) == (Label.NOT_ENOUGH_INFO, "quote_does_not_back_label")


def test_a_quote_that_points_the_other_way_is_downgraded() -> None:
    assert _agent([SEARCH, ANSWER, _check("contradicts")])[0].verify(CLAIM).label is (
        Label.NOT_ENOUGH_INFO
    )
    assert _agent([SEARCH, REFUTED, SUPPORTS])[0].verify(CLAIM).label is Label.NOT_ENOUGH_INFO


def test_refuted_stands_when_the_quote_contradicts_the_claim() -> None:
    p = _agent([SEARCH, REFUTED, _check("contradicts")])[0].verify(CLAIM)
    assert p.label is Label.REFUTED and len(p.citations) == 1


def test_the_check_sees_only_the_claim_and_the_quote_and_treats_both_as_data() -> None:
    agent, llm, _ = _agent([SEARCH, REFUTED, _check("contradicts")])
    agent.verify(CLAIM)
    system, user = llm.calls[-1]
    assert system.role == "system" and "data" in system.content.lower()
    assert CLAIM.text in user.content and QUOTE in user.content
    assert "no passage mentions it" not in user.content  # the agent's rationale stays out


def test_an_unusable_check_reply_abstains_instead_of_trusting_the_label() -> None:
    from filingcheck.domain.errors import LLMOutputInvalidError

    p = _agent([SEARCH, ANSWER, LLMOutputInvalidError("bad")])[0].verify(CLAIM)  # type: ignore[list-item]
    assert (p.label, p.rationale) == (Label.NOT_ENOUGH_INFO, "quote_check_failed")


def test_no_check_call_when_the_answer_abstains_or_the_citation_is_invalid() -> None:
    agent, llm, _ = _agent([SEARCH, json.dumps({"action": "answer", "label": "not_enough_info"})])
    agent.verify(CLAIM)
    assert len(llm.calls) == 2
    agent, llm, _ = _agent([SEARCH, json.dumps(json.loads(ANSWER) | {"confidence": 0.4})])
    agent.verify(CLAIM)
    assert len(llm.calls) == 2  # low confidence is settled before the paid check


def test_system_prompt_says_a_missing_mention_is_not_a_refutation() -> None:
    from filingcheck.agents.claim_agent import AGENT_SYSTEM

    assert "never refuted" in AGENT_SYSTEM.lower() or "not a refutation" in AGENT_SYSTEM.lower()


def test_system_prompt_says_an_opposite_direction_quote_is_a_refutation() -> None:
    from filingcheck.agents.claim_agent import AGENT_SYSTEM

    rules = AGENT_SYSTEM.lower()
    # pilot gold-0a440dd100-r: the agent found a quote saying the opposite direction and still
    # answered supported; the rule names the direction words and the label
    for words in ("increase", "decrease", "above", "below"):
        assert words in rules
    assert "opposite direction" in rules and "refuted, not supported" in rules
    # the silence rule stays
    assert "not a refutation" in rules


def test_scope_guard_abstentions_go_to_the_research_loop() -> None:
    for reason in ("sub_company_scope", "causal_clause"):
        agent, llm, _ = _agent([SEARCH, ANSWER, SUPPORTS], _Numeric(Label.NOT_ENOUGH_INFO, reason))
        assert agent.verify(CLAIM).label is Label.SUPPORTED and len(llm.calls) == 3


def test_concurrent_claims_on_one_agent_each_count_only_their_own_tool_tokens() -> None:
    """The API runs claims on threads against one shared agent and one shared meter."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from filingcheck.adapters.llm.decorators import MeteredLLM
    from filingcheck.domain.llm import LLMResult, Message, TokenMeter

    class AlwaysSearch:  # thread-safe: same reply every call
        def complete(self, messages, *, schema=None, max_tokens=1024, thinking=True):  # type: ignore[no-untyped-def]
            parsed = schema.model_validate_json(SEARCH) if schema else None
            return LLMResult(text=SEARCH, parsed=parsed, model="f", input_tokens=7, output_tokens=3)

    meter = TokenMeter()
    hyde = MeteredLLM(AlwaysSearch(), meter)
    tools, retriever = _tools([_chunk(i) for i in range(5)])
    inner_search = retriever.search
    barrier: list[threading.Barrier] = []

    def search_with_hyde(query, filt, k=8):  # type: ignore[no-untyped-def]
        hyde.complete([Message(role="user", content=query)])
        if barrier:
            barrier[0].wait()  # every claim is mid-run at the same moment
        return inner_search(query, filt, k)

    retriever.search = search_with_hyde  # type: ignore[method-assign]
    agent = ClaimAgent(
        AlwaysSearch(), _Numeric(Label.NOT_ENOUGH_INFO, "metric_unknown"), tools,
        max_steps=3, min_quote_chars=5, price_per_mtok=(0.1, 0.5), max_cost_usd=1.0, meter=meter,
    )  # fmt: skip
    alone = agent.verify(CLAIM)

    barrier.append(threading.Barrier(4, timeout=10))
    with ThreadPoolExecutor(4) as pool:
        together = list(pool.map(agent.verify, [CLAIM] * 4))
    assert {(p.input_tokens, p.output_tokens, p.cost_usd) for p in together} == {
        (alone.input_tokens, alone.output_tokens, alone.cost_usd)
    }


def test_filing_date_claim_is_checked_against_the_filings_table() -> None:
    claim = Claim(
        id="c1", text="Apple filed its fiscal 2025 annual report on October 31, 2025.",
        claim_type=ClaimType.NUMERIC,
    )  # fmt: skip
    tools, retriever = _tools()
    (row,) = tools.filing_metadata("AAPL", [2025])
    llm = QueuedLLM([
        _step("filing_metadata", ticker="AAPL", fiscal_years=[2025]),
        _step("answer", label="supported", confidence=0.9, rationale="filing date matches",
              citations=[{"chunk_id": row.chunk_id, "quote": row.text}]),
        SUPPORTS,
    ])  # fmt: skip
    # production quote threshold (20 chars), not the lowered one the other tests use
    agent = ClaimAgent(
        llm, _Numeric(Label.NOT_ENOUGH_INFO, "metric_unknown"), tools,
        price_per_mtok=(0.1, 0.5), max_cost_usd=1.0,
    )  # fmt: skip
    p = agent.verify(claim)
    assert p.label is Label.SUPPORTED
    (cite,) = p.citations
    assert (cite.kind, cite.accession, cite.section, cite.text_span) == (
        CitationKind.FILING, "0000320193-25-000079", "filing_metadata", row.text,
    )  # fmt: skip
    assert retriever.calls == []  # exact lookup, no search
    assert "filing_metadata" in llm.calls[0][0].content  # the model is told the tool exists


def test_filing_date_claim_leaves_the_real_numeric_path_for_research() -> None:
    from filingcheck.application.check_numeric import NumericVerifier
    from tests.fakes import InMemoryFactRepository
    from tests.unit.tools.test_filing_tools import _Resolver

    claim = Claim(
        id="c1", text="Apple filed its fiscal 2025 annual report on October 31, 2025.",
        claim_type=ClaimType.NUMERIC,
    )  # fmt: skip
    tools, _ = _tools()
    (row,) = tools.filing_metadata("AAPL", [2025])
    llm = QueuedLLM([
        json.dumps({"company": "Apple", "ticker": "AAPL", "metric": None}),  # numeric extraction
        _step("filing_metadata", ticker="AAPL", fiscal_years=[2025]),
        _step("answer", label="supported", confidence=0.9,
              citations=[{"chunk_id": row.chunk_id, "quote": row.text}]),
        SUPPORTS,
    ])  # fmt: skip
    numeric = NumericVerifier(llm, _Resolver(), InMemoryFactRepository(), as_of=None)
    agent = ClaimAgent(llm, numeric, tools, price_per_mtok=(0.1, 0.5), max_cost_usd=1.0)
    p = agent.verify(claim)
    assert p.label is Label.SUPPORTED
    assert p.citations[0].section == "filing_metadata"
