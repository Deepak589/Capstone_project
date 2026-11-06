"""Adapter: Langfuse (v2 SDK, matches the v2 server in docker-compose) -> Tracer.

The SDK batches in a background thread and flushes at process exit. Any SDK error is logged
and swallowed: losing a trace must never fail a check."""

from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)


class LangfuseTracer:
    def __init__(self, client: Any) -> None:
        self._client = client  # langfuse.Langfuse

    def event(self, name: str, **data: object) -> None:
        try:
            self._client.event(name=name, metadata=data)
        except Exception as e:  # SDK errors must not escape (see module docstring)
            log.warning("langfuse event failed: %s", e)

    def generation(self, name: str, **data: object) -> None:
        error = data.get("error")
        try:
            self._client.generation(
                name=name,
                model=data.get("model"),
                input=data.get("input"),
                output=data.get("output"),
                usage_details={
                    "input": data.get("input_tokens", 0),
                    "output": data.get("output_tokens", 0),
                },
                metadata={k: data.get(k) for k in ("latency_s", "cached", "error")},
                level="ERROR" if error else "DEFAULT",
                status_message=error,
            )
        except Exception as e:  # SDK errors must not escape (see module docstring)
            log.warning("langfuse generation failed: %s", e)
