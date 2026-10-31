from types import SimpleNamespace
from typing import Any

import anthropic
import httpx
import pytest
from pydantic import BaseModel

from filingcheck.adapters.llm.anthropic import AnthropicLLM
from filingcheck.domain.errors import LLMError, LLMOutputInvalidError, RateLimitedError
from filingcheck.domain.llm import Message

_REQ = httpx.Request("POST", "https://api.anthropic.com/v1/messages")


class _Out(BaseModel):
    label: str


class _FakeClient:
    def __init__(self, text: str = "ok", error: Exception | None = None) -> None:
        self.kwargs: dict[str, Any] = {}
        self._text, self._error = text, error
        self.messages = self

    def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        if self._error is not None:
            raise self._error
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=self._text)],
            usage=SimpleNamespace(input_tokens=10, output_tokens=5),
        )


def _user(text: str = "hi") -> list[Message]:
    return [Message(role="user", content=text)]


def test_system_messages_go_to_system_param() -> None:
    client = _FakeClient("hello")
    AnthropicLLM(client, "m").complete([Message(role="system", content="be brief"), *_user()])
    assert client.kwargs["system"] == "be brief"
    assert client.kwargs["messages"] == [{"role": "user", "content": "hi"}]


def test_fenced_json_is_parsed() -> None:
    client = _FakeClient('```json\n{"label": "refuted"}\n```')
    out = AnthropicLLM(client, "m").complete(_user(), schema=_Out)
    assert out.parsed == _Out(label="refuted")
    assert out.input_tokens == 10


def test_invalid_json_raises_domain_error() -> None:
    with pytest.raises(LLMOutputInvalidError):
        AnthropicLLM(_FakeClient("not json"), "m").complete(_user(), schema=_Out)


def test_rate_limit_maps_to_retryable_error() -> None:
    err = anthropic.RateLimitError(
        "slow down", response=httpx.Response(429, request=_REQ), body=None
    )
    with pytest.raises(RateLimitedError) as exc:
        AnthropicLLM(_FakeClient(error=err), "m").complete(_user())
    assert exc.value.retryable


def test_connection_error_is_retryable() -> None:
    err = anthropic.APIConnectionError(request=_REQ)
    with pytest.raises(LLMError) as exc:
        AnthropicLLM(_FakeClient(error=err), "m").complete(_user())
    assert exc.value.retryable


def test_server_error_retryable_client_error_not() -> None:
    server = anthropic.InternalServerError(
        "boom", response=httpx.Response(500, request=_REQ), body=None
    )
    bad = anthropic.BadRequestError("bad", response=httpx.Response(400, request=_REQ), body=None)
    with pytest.raises(LLMError) as e1:
        AnthropicLLM(_FakeClient(error=server), "m").complete(_user())
    with pytest.raises(LLMError) as e2:
        AnthropicLLM(_FakeClient(error=bad), "m").complete(_user())
    assert e1.value.retryable
    assert not e2.value.retryable


def test_sdk_exceptions_never_escape() -> None:
    err = anthropic.APIConnectionError(request=_REQ)
    with pytest.raises(LLMError) as exc:
        AnthropicLLM(_FakeClient(error=err), "m").complete(_user())
    assert not isinstance(exc.value, anthropic.APIError)
    assert isinstance(exc.value.__cause__, anthropic.APIError)
