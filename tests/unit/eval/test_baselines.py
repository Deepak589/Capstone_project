from collections.abc import Sequence

from pydantic import BaseModel

from filingcheck.domain.errors import LLMOutputInvalidError
from filingcheck.domain.llm import LLMResult, Message
from filingcheck.domain.models import Claim, ClaimType, Label
from filingcheck.domain.ports import Verifier
from filingcheck.eval.baselines import PlainLLMVerifier
from tests.fakes import FakeLLM

CLAIM = Claim(
    id="c1",
    text="Apple reported revenue of $391.0 billion in fiscal 2024.",
    claim_type=ClaimType.NUMERIC,
)


def test_plain_llm_returns_the_models_label_without_citations() -> None:
    llm = FakeLLM('{"label": "supported", "confidence": 0.8, "rationale": "I recall this."}')
    pred = PlainLLMVerifier(llm).verify(CLAIM)
    assert pred.claim_id == "c1"
    assert pred.label is Label.SUPPORTED
    assert pred.confidence == 0.8
    assert pred.citations == ()


def test_plain_llm_sends_only_the_claim_text() -> None:
    llm = FakeLLM('{"label": "refuted", "confidence": 0.5, "rationale": ""}')
    PlainLLMVerifier(llm).verify(CLAIM)
    (messages,) = llm.calls
    user = [m.content for m in messages if m.role == "user"]
    assert user == [CLAIM.text]


class _BadLLM:
    def complete(
        self,
        messages: Sequence[Message],
        *,
        schema: type[BaseModel] | None = None,
        max_tokens: int = 1024,
        thinking: bool = True,
    ) -> LLMResult:
        raise LLMOutputInvalidError("not json")


def test_plain_llm_abstains_when_the_answer_is_not_in_the_schema() -> None:
    pred = PlainLLMVerifier(_BadLLM()).verify(CLAIM)
    assert pred.label is Label.NOT_ENOUGH_INFO
    assert pred.confidence == 0.0
    assert pred.error == "LLMOutputInvalidError"


def test_plain_llm_is_a_verifier_named_plain_llm() -> None:
    v = PlainLLMVerifier(FakeLLM())
    assert isinstance(v, Verifier)
    assert v.name == "plain_llm"


def test_plain_llm_passes_the_cache_flag_through() -> None:
    from filingcheck.adapters.llm.decorators import CachedLLM
    from tests.fakes import FakeCache

    llm = CachedLLM(FakeLLM('{"label": "refuted", "confidence": 0.5}'), FakeCache(), model="m")
    v = PlainLLMVerifier(llm)
    assert not v.verify(CLAIM).cached
    assert v.verify(CLAIM).cached


def test_plain_llm_turns_thinking_off() -> None:
    llm = FakeLLM('{"label": "refuted", "confidence": 0.5}')
    PlainLLMVerifier(llm).verify(CLAIM)
    assert llm.thinking == [False]
