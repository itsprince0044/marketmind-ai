"""MarketMind MCP server: exposes the research tools to any MCP client (Claude Code, Claude Desktop, ...).

    cd backend && .venv/bin/python -m app.mcp_server        # stdio transport

Read-only: it serves the local database and never calls market-data providers.
"""

from mcp.server.mcpserver import MCPServer

from app.research.tools import TOOLS

INSTRUCTIONS = (
    "MarketMind serves stored US end-of-day market data, SEC filings and model forecasts. Data is not live: "
    "always state the session date and retrieved_at time of what you report, flag stale or missing data, keep "
    "facts (prices, filings) apart from interpretation and from model forecasts, and report a forecast's "
    "backtest verdict alongside it. Nothing here is investment advice."
)

server = MCPServer("marketmind", instructions=INSTRUCTIONS)
for fn in TOOLS:
    server.add_tool(fn)

if __name__ == "__main__":
    server.run()
