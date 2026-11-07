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
    """`create` for free text, `parse` for structured output (like the SDK)."""

    def __init__(
        self, text: str = "ok", error: Exception | None = None, no_parsed: bool = False
    ) -> None:
        self.kwargs: dict[str, Any] = {}
        self.method = ""
        self._text, self._error, self._no_parsed = text, error, no_parsed
        self.messages = self

    def _response(self, parsed: Any = None) -> Any:
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=self._text)],
            usage=SimpleNamespace(input_tokens=10, output_tokens=5),
            parsed_output=parsed,
            stop_reason="end_turn",
        )

    def create(self, **kwargs: Any) -> Any:
        self.kwargs, self.method = kwargs, "create"
        if self._error is not None:
            raise self._error
        return self._response()

    def parse(self, **kwargs: Any) -> Any:
        self.kwargs, self.method = kwargs, "parse"
        if self._error is not None:
            raise self._error
        if self._no_parsed:  # e.g. stop_reason max_tokens or refusal
            return self._response(None)
        return self._response(kwargs["output_format"].model_validate_json(self._text))


def _user(text: str = "hi") -> list[Message]:
    return [Message(role="user", content=text)]


def test_system_messages_go_to_system_param() -> None:
    client = _FakeClient("hello")
    AnthropicLLM(client, "m").complete([Message(role="system", content="be brief"), *_user()])
    assert client.kwargs["system"] == "be brief"
    assert client.kwargs["messages"] == [{"role": "user", "content": "hi"}]


def test_schema_requests_use_api_structured_outputs_not_prompt_wording() -> None:
    # Prompt-only JSON failed live: with thinking off, Sonnet 5.5 wrote reasoning before the JSON.
    client = _FakeClient('{"label": "refuted"}')
    out = AnthropicLLM(client, "m").complete(_user(), schema=_Out)
    assert client.method == "parse"
    assert client.kwargs["output_format"] is _Out
    assert "system" not in client.kwargs or "schema" not in str(client.kwargs["system"])
    assert out.parsed == _Out(label="refuted")
    assert out.input_tokens == 10


def test_free_text_requests_use_create() -> None:
    client = _FakeClient("hello")
    assert AnthropicLLM(client, "m").complete(_user()).text == "hello"
    assert client.method == "create"


def test_output_that_fails_the_schema_raises_domain_error() -> None:
    with pytest.raises(LLMOutputInvalidError):
        AnthropicLLM(_FakeClient("not json"), "m").complete(_user(), schema=_Out)


def test_missing_parsed_output_raises_domain_error() -> None:
    with pytest.raises(LLMOutputInvalidError):
        AnthropicLLM(_FakeClient(no_parsed=True), "m").complete(_user(), schema=_Out)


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


def test_thinking_is_left_to_the_model_default_unless_turned_off() -> None:
    client = _FakeClient()
    AnthropicLLM(client, "m").complete(_user())
    assert "thinking" not in client.kwargs
    AnthropicLLM(client, "claude-sonnet-5-5").complete(_user(), thinking=False)
    assert client.kwargs["thinking"] == {"type": "between_tools"}  # `disabled` 400s on Sonnet 5.5


def test_thinking_off_uses_disabled_on_haiku() -> None:
    # Haiku 5.5 takes `disabled` (at effort high or below; its default is medium).
    # It rejects `between_tools`, which only Sonnet 5.5 accepts.
    client = _FakeClient()
    AnthropicLLM(client, "claude-haiku-5-5").complete(_user(), thinking=False)
    assert client.kwargs["thinking"] == {"type": "disabled"}
