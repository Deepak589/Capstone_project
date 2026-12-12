"""FilingCheck MCP server: the agent's tools (filing search, section reader, XBRL lookup,
filing metadata)
over the Model Context Protocol, so any MCP client can use them, not only our agent.

Thin wrapper: all rules live in `FilingTools`. Read-only; a bad call comes back as a tool
error whose message tells the agent how to fix it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from filingcheck.domain.errors import ExternalServiceError, ToolInputError
from filingcheck.tools.filing_tools import FactResult, FilingInfo, FilingTools, SearchHit

_T = TypeVar("_T")


def _call(fn: Callable[[], _T]) -> _T:
    """Agent mistakes and outages come back as readable tool errors, never stack traces."""
    try:
        return fn()
    except ToolInputError as e:
        raise ToolError(str(e)) from e
    except ExternalServiceError as e:
        raise ToolError(f"{e.service} unavailable; try again or answer not_enough_info") from e


INSTRUCTIONS = (
    "Read-only tools over one company's SEC 10-K/10-Q filings and XBRL facts. Always pass a "
    "ticker. Filings filed after the server's as-of date are invisible."
)


def build_mcp_server(tools: FilingTools) -> MCPServer:
    server = MCPServer("filingcheck", instructions=INSTRUCTIONS)

    @server.tool()
    def filing_search(
        ticker: str,
        query: str,
        fiscal_years: list[int],
        fiscal_period: str | None = None,
        sections: list[str] | None = None,
        k: int = 6,
    ) -> list[SearchHit]:
        """Search one company's 10-K and 10-Q text. fiscal_years: 1-3 years (e.g. the claim's
        year and the year before). fiscal_period: FY, Q1, Q2, Q3 or Q4 to restrict to one
        period. sections boost (not filter): business, risk_factors, mdna, market_risk,
        financial_statements, notes, other. Returns passages with a chunk_id to cite."""
        return _call(
            lambda: tools.filing_search(ticker, query, fiscal_years, fiscal_period, sections, k)
        )

    @server.tool()
    def section_reader(chunk_id: str, before: int = 1, after: int = 1) -> list[SearchHit]:
        """Read the passages just before and after a filing_search hit (0-3 each side), to see
        the full context of a passage."""
        return _call(lambda: tools.section_reader(chunk_id, before, after))

    @server.tool()
    def xbrl_lookup(ticker: str, metric: str, fiscal_year: int, fiscal_period: str) -> FactResult:
        """The reported XBRL value for one fiscal period. metric: revenue, net_income,
        operating_income, eps_basic, eps_diluted, total_assets, total_liabilities, cash,
        operating_cash_flow, rnd_expense. fiscal_period: FY, Q1, Q2, Q3 or Q4."""
        return _call(lambda: tools.xbrl_lookup(ticker, metric, fiscal_year, fiscal_period))

    @server.tool()
    def filing_metadata(ticker: str, fiscal_years: list[int]) -> list[FilingInfo]:
        """Exact details of one company's 10-K and 10-Q filings for 1-3 fiscal years: form,
        fiscal period, period end date, filing date, accession. Use for claims about when a
        filing was made or when a fiscal period ended. Cite chunk_id and quote the whole text."""
        return _call(lambda: tools.filing_metadata(ticker, fiscal_years))

    return server
