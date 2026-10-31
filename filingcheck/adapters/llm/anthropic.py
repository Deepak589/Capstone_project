"""Adapter: Anthropic SDK -> LLMPort. Translates SDK errors into domain errors."""

from __future__ import annotations

import json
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
    ) -> LLMResult:
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        chat = [{"role": m.role, "content": m.content} for m in messages if m.role != "system"]
        if schema is not None:
            system += "\n\nRespond with JSON only, matching this schema:\n" + json.dumps(
                schema.model_json_schema()
            )
        try:
            resp = self._client.messages.create(
                model=self._model,
                max_tokens=max_tokens,
                system=system or anthropic.NOT_GIVEN,
                messages=chat,
            )
        except anthropic.RateLimitError as e:
            raise RateLimitedError(str(e)) from e
        except (anthropic.APIConnectionError, anthropic.APITimeoutError) as e:
            raise LLMError(f"connection failed: {e}", retryable=True) from e
        except anthropic.APIStatusError as e:
            raise LLMError(f"API error {e.status_code}: {e}", retryable=e.status_code >= 500) from e
        except anthropic.APIError as e:
            raise LLMError(str(e)) from e

        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        parsed = None
        if schema is not None:
            try:
                parsed = schema.model_validate_json(_strip_fences(text))
            except ValidationError as e:
                raise LLMOutputInvalidError(f"response did not match {schema.__name__}") from e
        return LLMResult(
            text=text,
            parsed=parsed,
            model=self._model,
            input_tokens=resp.usage.input_tokens,
            output_tokens=resp.usage.output_tokens,
        )


def _strip_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else ""
        t = t.rsplit("```", 1)[0]
    return t.strip()
