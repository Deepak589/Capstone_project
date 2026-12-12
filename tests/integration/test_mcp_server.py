"""The FilingCheck MCP server through a real MCP client (in-memory transport, no network):
the same protocol path the agent uses."""

from datetime import date

import anyio
import pytest
from mcp.client.client import Client

from filingcheck.tools.mcp_server import build_mcp_server
from tests.unit.tools.test_filing_tools import _chunk, _tools


def _run(coro_fn):  # type: ignore[no-untyped-def]
    return anyio.run(coro_fn)


def test_server_lists_the_read_only_tools() -> None:
    tools, _ = _tools()

    async def go() -> list[str]:
        async with Client(build_mcp_server(tools)) as client:
            return sorted(t.name for t in (await client.list_tools()).tools)

    assert _run(go) == ["filing_metadata", "filing_search", "section_reader", "xbrl_lookup"]


def test_filing_search_round_trips_structured_hits() -> None:
    tools, _ = _tools([_chunk(i) for i in range(3)])

    async def go():  # type: ignore[no-untyped-def]
        async with Client(build_mcp_server(tools)) as client:
            return await client.call_tool(
                "filing_search", {"ticker": "AAPL", "query": "suppliers", "fiscal_years": [2025]}
            )

    res = _run(go)
    assert not res.is_error
    (hit,) = res.structured_content["result"]
    assert hit["chunk_id"] == "acc:v1:3" and hit["filed"] == date(2025, 10, 31).isoformat()


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("filing_search", {"ticker": "NOPE", "query": "q", "fiscal_years": [2025]}),
        ("section_reader", {"chunk_id": "missing"}),
        ("xbrl_lookup", {"ticker": "AAPL", "metric": "ebitda", "fiscal_year": 2025,
                         "fiscal_period": "FY"}),
    ],
)  # fmt: skip
def test_bad_calls_come_back_as_tool_errors_the_agent_can_read(
    tool: str, args: dict[str, object]
) -> None:
    tools, _ = _tools()

    async def go():  # type: ignore[no-untyped-def]
        async with Client(build_mcp_server(tools)) as client:
            return await client.call_tool(tool, args)

    res = _run(go)
    assert res.is_error
    assert "unknown" in res.content[0].text
