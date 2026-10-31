"""Test layers are marked by directory, so `pytest -m unit` etc. just works.

- unit:        pure logic + adapters with fake clients. Fast, no network, no Docker.
- integration: our code against real infrastructure we run (Postgres, filesystem,
               real SDK wiring). No paid or internet APIs.
- smoke:       the real entry points start and answer (CLI now, API later).
- live:        real external services (SEC, Anthropic). Opt-in only.
"""

from __future__ import annotations

from pathlib import Path

import pytest

_LAYERS = ("unit", "integration", "smoke")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    for item in items:
        parts = Path(str(item.fspath)).parts
        for layer in _LAYERS:
            if layer in parts:
                item.add_marker(getattr(pytest.mark, layer))
