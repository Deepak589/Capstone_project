"""Contract tests: every LLMPort implementation must pass these (Liskov)."""

from collections.abc import Callable

import pytest
from pydantic import BaseModel

from filingcheck.domain.llm import LLMResult, Message
from filingcheck.domain.ports import LLMPort
from tests.fakes import FakeLLM


class _Answer(BaseModel):
    label: str


def _anthropic() -> LLMPort:
    from filingcheck.bootstrap import default_llm_factory
    from filingcheck.config import Settings

    settings = Settings()
    if settings.anthropic_api_key is None:
        pytest.skip("ANTHROPIC_API_KEY not set")
    return default_llm_factory().create("anthropic", settings)


IMPLEMENTATIONS: list[object] = [
    pytest.param(lambda: FakeLLM(reply='{"label": "supported"}'), id="fake"),
    pytest.param(_anthropic, id="anthropic", marks=pytest.mark.live),
]


@pytest.fixture(params=IMPLEMENTATIONS)
def llm(request: pytest.FixtureRequest) -> LLMPort:
    make: Callable[[], LLMPort] = request.param
    return make()


def test_returns_llm_result(llm: LLMPort) -> None:
    out = llm.complete([Message(role="user", content="Reply with the word ok.")], max_tokens=16)
    assert isinstance(out, LLMResult)
    assert out.text


def test_schema_is_parsed(llm: LLMPort) -> None:
    out = llm.complete(
        [Message(role="user", content='Return {"label": "supported"} as JSON.')],
        schema=_Answer,
        max_tokens=64,
    )
    assert isinstance(out.parsed, _Answer)
