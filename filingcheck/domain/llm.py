"""Messages exchanged with LLM ports. Kept apart from business entities."""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any

from pydantic import BaseModel, ConfigDict


class Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    role: str  # "system" | "user" | "assistant"
    content: str


class LLMResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str
    parsed: Any = None  # populated when a response schema was requested
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cached: bool = False  # served from the LLM cache: tokens are the original call's, cost was 0


class TokenMeter:
    """Running token total for one claim. Shared by the agent and the LLMs that tools use
    (e.g. HyDE), so the per-claim spend cap sees every call.

    The counts live in a ContextVar: claims verified on different threads (the API) each
    see their own total. `reset()` starts a new count for the current context; tasks and
    worker threads started after it share that count."""

    def __init__(self) -> None:
        self._counts: ContextVar[list[int]] = ContextVar(f"token_meter_{id(self)}")

    def _get(self) -> list[int]:
        counts = self._counts.get(None)
        if counts is None:
            counts = [0, 0]
            self._counts.set(counts)
        return counts

    def reset(self) -> None:
        self._counts.set([0, 0])

    @property
    def input_tokens(self) -> int:
        return self._get()[0]

    @input_tokens.setter
    def input_tokens(self, value: int) -> None:
        self._get()[0] = value

    @property
    def output_tokens(self) -> int:
        return self._get()[1]

    @output_tokens.setter
    def output_tokens(self, value: int) -> None:
        self._get()[1] = value
