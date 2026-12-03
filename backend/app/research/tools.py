"""Research tools shared by the MCP server and the in-app assistant.

Read-only by design: they serve stored data only and never call a price provider or the SEC, so a model
can't trigger provider calls or change the database. Every result says where its data came from and when.
"""

from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy.orm import Session

from app import main as api
from app.db import get_engine
from app.markets import MARKETS
from app.services.scanner import SIGNALS, Filters

Signal = Literal[tuple(SIGNALS)]
Market = Literal[tuple(MARKETS)]  # US, UK, IN, PH
SNAPSHOT_COLUMNS = ["symbol", "date", "close", "change_pct", "volume", "relative_volume", "rsi_14", "return_20d",
                    "pct_from_52w_high", "change_zscore"]


def _run(fn, *args, **kwargs) -> dict[str, Any]:
    with Session(get_engine()) as session:
        try:
            result = fn(session, *args, **kwargs)
        except HTTPException as exc:
            raise ToolError(str(exc.detail)) from None
    return jsonable_encoder(result | {"retrieved_at": datetime.now(timezone.utc).isoformat()})


def _snapshot(rows: list[dict]) -> list[dict]:
    return [{k: r.get(k) for k in SNAPSHOT_COLUMNS} for r in rows]


def market_overview(market: Market = "US") -> dict[str, Any]:
    """A market's clock (open/closed, last completed session) plus the latest stored end-of-day snapshot of its
    index ETF (SPY/QQQ for the US), the biggest unusual moves and the most active stocks in the stored universe."""
    proxies = {MARKETS[market].index_proxy} | ({"QQQ"} if market == "US" else set())

    def run(session: Session) -> dict:
        scan = lambda signal=None, limit=5: api.scanner(  # noqa: E731
            session, Filters(), signal=signal and api.SignalName(signal), limit=limit, market=market)
        movers, active = scan("unusual_move"), scan("most_active")
        return {
            "market_status": api.market_status(market),
            "index_etfs": _snapshot([r for r in scan(limit=500)["results"] if r["symbol"] in proxies]),
            "unusual_moves": _snapshot(movers["results"]),
            "most_active": _snapshot(active["results"]),
            "stale_symbols_excluded": movers.get("stale_symbols", []),
            "calendar_warning": movers.get("calendar_warning"),
            "source": f"{MARKETS[market].data_source} daily bars stored locally (end of day, not live)",
        }
    return _run(run)


def search_stocks(query: str) -> dict[str, Any]:
    """Find stored stocks in any market whose ticker starts with `query` (e.g. "AA"). Returns ticker, market,
    exchange and the latest stored session. Only stocks already ingested are searchable."""
    if not query.replace(".", "").replace("-", "").isalnum() or len(query) > 10:
        raise ToolError("query must be 1-10 letters, digits, '.' or '-'")
    return _run(lambda s: {"matches": api.search_stocks(s, q=query)})


def stock_analysis(symbol: str, market: Market = "US") -> dict[str, Any]:
    """Technical picture of one stored stock (prices in the listing's own currency, see meta.currency): the latest end-of-day bar with indicators (SMA 20/50/200,
    RSI 14, MACD, relative volume, 20-day volatility, 52-week range, crossovers), the last 10 sessions, and
    a data-quality report (missing sessions, staleness)."""
    def run(session: Session) -> dict:
        data = api.daily_history(symbol, session, provider=None, refresh=False, outputsize=10, market=market)
        recent = [{k: b[k] for k in ("date", "open", "high", "low", "close", "volume", "change_pct")}
                  for b in data["bars"]]
        return {"meta": data["meta"], "data_quality": data["validation"], "latest": data["latest"],
                "recent_sessions": recent}
    return _run(run)


def scan_stocks(signal: Signal, limit: int = 10, market: Market = "US") -> dict[str, Any]:
    """Stored stocks in one market matching a scanner signal on their latest session. Signals: """
    def run(session: Session) -> dict:
        out = api.scanner(session, Filters(), signal=api.SignalName(signal), limit=max(1, min(limit, 25)),
                          market=market)
        return out | {"results": _snapshot(out["results"])}
    return _run(run)


scan_stocks.__doc__ += "; ".join(f"{k} = {v.description}" for k, v in SIGNALS.items())


def stock_news(symbol: str, limit: int = 10, market: Market = "US") -> dict[str, Any]:
    """Stored SEC EDGAR filings for one US stock (8-K events, earnings releases, insider Form 4 trades,
    10-K/10-Q), newest first, each with an evidence-based assessment and the market-adjusted price reaction.
    Other markets have no filings source yet."""
    return _run(lambda s: api.stock_news(symbol, s, sec=None, refresh=False, limit=max(1, min(limit, 25)),
                                         market=market))


def forecast_report(symbol: str, market: Market = "US") -> dict[str, Any]:
    """Latest stored next-session forecasts for one stock (probability of an up close, 90% price range, the
    factors behind it) with each model's out-of-sample backtest record and live accuracy over 90 days.
    Always report the verdict: a model that doesn't beat the base rate has no demonstrated edge."""
    return _run(lambda s: api.forecast(symbol, s, market=market))


TOOLS = [market_overview, search_stocks, stock_analysis, scan_stocks, stock_news, forecast_report]
