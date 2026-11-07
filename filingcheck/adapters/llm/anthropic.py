"""Adapter: Anthropic SDK -> LLMPort. Translates SDK errors into domain errors."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import anthropic
from pydantic import BaseModel, ValidationError

from filingcheck.domain.errors import LLMError, LLMOutputInvalidError, RateLimitedError
from filingcheck.domain.llm import LLMResult, Message


class AnthropicLLM:
    def __init__(self, client: Any, model: str) -> None:
        self._client = client
        self._model = model

    def complete(
        self,
        messages: Sequence[Message],
        *,
        schema: type[BaseModel] | None = None,
        max_tokens: int = 1024,
        thinking: bool = True,
    ) -> LLMResult:
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        chat = [{"role": m.role, "content": m.content} for m in messages if m.role != "system"]
        extra: dict[str, Any] = {}
        if schema is not None:
            # API structured outputs: the response is constrained to the schema. Asking for JSON
            # in the prompt failed live: with thinking off, the model wrote reasoning first.
            extra["output_format"] = schema
        if not thinking:
            # Sonnet 5.5 rejects `disabled` (400) and needs `between_tools`; Haiku 5.5 takes
            # `disabled`. Unsupported values are a non-retryable 400, so a bad switch fails loudly.
            off = "between_tools" if self._model.startswith("claude-sonnet-5-5") else "disabled"
            extra["thinking"] = {"type": off}
        call = self._client.messages.parse if schema is not None else self._client.messages.create
        try:
            resp = call(
                model=self._model,
                max_tokens=max_tokens,
                system=system or anthropic.NOT_GIVEN,
                messages=chat,
                **extra,
            )
        except anthropic.RateLimitError as e:
            raise RateLimitedError(str(e)) from e
        except (anthropic.APIConnectionError, anthropic.APITimeoutError) as e:
            raise LLMError(f"connection failed: {e}", retryable=True) from e
        except anthropic.APIStatusError as e:
            raise LLMError(f"API error {e.status_code}: {e}", retryable=e.status_code >= 500) from e
        except anthropic.APIError as e:
            raise LLMError(str(e)) from e
        except ValidationError as e:  # SDK validates the structured output against `schema`
            raise LLMOutputInvalidError(f"response did not match {schema}") from e

        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        parsed = None
        if schema is not None:
            parsed = resp.parsed_output
            if parsed is None:  # e.g. stop_reason max_tokens or refusal
                raise LLMOutputInvalidError(
                    f"no {schema.__name__} in response (stop_reason={resp.stop_reason})"
                )
        return LLMResult(
            text=text,
            parsed=parsed,
            model=self._model,
            input_tokens=resp.usage.input_tokens,
            output_tokens=resp.usage.output_tokens,
        )
