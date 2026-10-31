"""In-memory fakes for ports. Domain and agent tests use these, never live services."""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel

from filingcheck.domain.llm import LLMResult, Message


class FakeLLM:
    def __init__(self, reply: str = "ok") -> None:
        self.reply = reply
        self.calls: list[list[Message]] = []

    def complete(
        self,
        messages: Sequence[Message],
        *,
        schema: type[BaseModel] | None = None,
        max_tokens: int = 1024,
    ) -> LLMResult:
        self.calls.append(list(messages))
        parsed = schema.model_validate_json(self.reply) if schema else None
        return LLMResult(text=self.reply, parsed=parsed, model="fake")


class FakeClock:
    """Deterministic time for rate-limit, retry and cache tests."""

    def __init__(self, start: float = 1000.0) -> None:
        self.t = start
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(round(seconds, 6))
        self.t += seconds

    def advance(self, seconds: float) -> None:
        self.t += seconds


class RecordingFetcher:
    """JsonFetcher fake: records URLs, returns canned JSON, can fail N times."""

    def __init__(
        self,
        responses: dict[str, dict[str, object]] | None = None,
        *,
        fail_first: int = 0,
        retryable: bool = True,
    ) -> None:
        from filingcheck.domain.errors import SourceUnavailableError

        self._responses = responses or {}
        self._fail_left = fail_first
        self._error = lambda: SourceUnavailableError("boom", service="sec", retryable=retryable)
        self.urls: list[str] = []

    def get_json(self, url: str) -> dict[str, object]:
        self.urls.append(url)
        if self._fail_left > 0:
            self._fail_left -= 1
            raise self._error()
        return self._responses.get(url, {})
