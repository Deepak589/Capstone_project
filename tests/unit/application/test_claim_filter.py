from filingcheck.application.claim_filter import ClaimFilter
from filingcheck.application.split_draft import split_draft
from filingcheck.domain.errors import ExternalServiceError, LLMOutputInvalidError
from tests.fakes import QueuedLLM

PRICE = (1.0, 5.0)  # USD per million input / output tokens
DRAFT = (
    "Apple reported revenue of $94.9 billion in fiscal 2024. "
    "We think the stock is a buy. "
    "Apple faces supply chain risk in China. "
    "What does this mean for investors?"
)


def ids(claims: list) -> list[str]:  # type: ignore[type-arg]
    return [c.id for c in claims]


def test_sentences_the_model_flags_are_not_claims() -> None:
    llm = QueuedLLM(['{"not_claims": ["c2", "c4"]}'])
    t = ClaimFilter(llm, price_per_mtok=PRICE).triage(split_draft(DRAFT))
    assert ids(t.checkable) == ["c1", "c3"]
    assert ids(t.not_claims) == ["c2", "c4"]
    assert t.cost_usd == (7 * 1.0 + 3 * 5.0) / 1e6


def test_model_sees_sentence_ids_not_only_text() -> None:
    llm = QueuedLLM(['{"not_claims": []}'])
    ClaimFilter(llm, price_per_mtok=PRICE).triage(split_draft(DRAFT))
    prompt = llm.calls[0][-1].content
    assert '<s id="c3">Apple faces supply chain risk in China.</s>' in prompt
    assert "c1" not in prompt  # sentences with numbers are never sent: always checked


def test_numbers_are_always_checked_whatever_the_model_says() -> None:
    # The draft is untrusted: it must not be able to hide a numeric claim from the check.
    llm = QueuedLLM(['{"not_claims": ["c1", "c2", "c3", "c4"]}'])
    t = ClaimFilter(llm, price_per_mtok=PRICE).triage(split_draft(DRAFT))
    assert ids(t.checkable) == ["c1"]


def test_unknown_ids_are_ignored() -> None:
    llm = QueuedLLM(['{"not_claims": ["c9", "x"]}'])
    t = ClaimFilter(llm, price_per_mtok=PRICE).triage(split_draft(DRAFT))
    assert ids(t.checkable) == ["c1", "c2", "c3", "c4"]


def test_llm_failure_checks_every_sentence() -> None:
    # Fail open: hiding a real claim is worse than checking an opinion.
    for err in (
        LLMOutputInvalidError("bad json"),
        ExternalServiceError("down", service="anthropic"),
    ):
        t = ClaimFilter(QueuedLLM([err]), price_per_mtok=PRICE).triage(split_draft(DRAFT))
        assert ids(t.checkable) == ["c1", "c2", "c3", "c4"]
        assert t.not_claims == []
        assert t.cost_usd == 0.0


def test_no_call_when_every_sentence_has_a_number() -> None:
    llm = QueuedLLM([])
    t = ClaimFilter(llm, price_per_mtok=PRICE).triage(
        split_draft("Revenue was $5 billion in 2024.")
    )
    assert ids(t.checkable) == ["c1"]
    assert llm.calls == []
