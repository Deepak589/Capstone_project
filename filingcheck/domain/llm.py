"""Messages exchanged with LLM ports. Kept apart from business entities."""

from __future__ import annotations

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
    (e.g. HyDE), so the per-claim spend cap sees every call."""

    def __init__(self) -> None:
        self.input_tokens = 0
        self.output_tokens = 0

    def reset(self) -> None:
        self.input_tokens = self.output_tokens = 0
