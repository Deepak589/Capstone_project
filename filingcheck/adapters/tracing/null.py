"""Tracer that does nothing. Used in tests and when Langfuse is not configured."""

from __future__ import annotations


class NullTracer:
    def event(self, name: str, **data: object) -> None:
        return None

    def generation(self, name: str, **data: object) -> None:
        return None
