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


def daily_briefing(market: Market = "US") -> dict[str, Any]:
    """Today's briefing for a market: the daily model's chance that the index and every stored stock closes
    higher next session, each stock's 90% price range (typical move), the stocks it leans most up and down on,
    the weekly agents' view, upcoming earnings, and the model's track record against saying "up" every day."""
    from app.services.briefing import daily_briefing as build
    return _run(lambda s: build(s, datetime.now(timezone.utc), market))


def stock_summary(symbol: str, market: Market = "US") -> dict[str, Any]:
    """One stock in plain words, ready to explain to a beginner: its last move and how unusual it was, how it
    behaved after similar days over 5 years (counts), the daily model's chance and 90% range with its record,
    what a normal day means for 1,000 invested, the weekly agents' votes, and upcoming earnings or dividends."""
    from app.services.briefing import stock_note
    return _run(lambda s: stock_note(s, symbol, datetime.now(timezone.utc), market))


def company_health(symbol: str, market: Market = "US") -> dict[str, Any]:
    """A company's health in plain checks (profit margin, sales growth, cash vs profit, debt, P/E, dividend yield,
    price steadiness), each with its number and one sentence. From its last full fiscal year in SEC filings."""
    from app.services.insights import health
    return _run(lambda s: health(s, symbol, market))


def market_map(market: Market = "US") -> dict[str, Any]:
    """The latest session's moves grouped by industry, with the best and worst stocks in each group and a
    one-line summary of the day. Use it for "what happened in the market today" and "why did my stock move"."""
    from app.services.insights import heatmap
    return _run(lambda s: heatmap(s, market))


def weekly_outlook(symbol: str | None = None) -> dict[str, Any]:
    """The weekly outlook (US, S&P 500 only): 11 prediction agents (trend, momentum, value, earnings surprise,
    LightGBM, ...) and a judge rank every stock for the next 5 trading days. Without a symbol: the judge's lean-up
    and lean-down lists, the market agent's risk checks, each agent's idea, weight and 5-year record. With a
    symbol: what each agent says about that stock."""
    if symbol:
        return _run(lambda s: api.outlook_stock(s, symbol=symbol))
    return _run(lambda s: api.outlook_endpoint(s))


def latest_headlines(symbol: str | None = None, market: Market = "US", limit: int = 15) -> dict[str, Any]:
    """Stored news headlines (title, publisher, time, link), newest first: one stock's or the whole market's.
    Each comes with the stock's last daily move and the agents' votes. Titles only: the articles aren't stored."""
    from app.services.feeds import list_headlines
    return _run(lambda s: {"items": list_headlines(s, market, symbol and symbol.upper(), max(1, min(limit, 30)))})


def earnings_calendar(market: Market = "US", days_ahead: int = 7, symbol: str | None = None) -> dict[str, Any]:
    """Upcoming earnings reports and ex-dividend dates (US: Nasdaq calendar). Only dates a source published."""
    return _run(lambda s: api.calendar(s, market=market, days_back=0, days_ahead=max(0, min(days_ahead, 30)),
                                       symbol=symbol))


def model_accuracy(market: Market = "US", window_days: int = 90) -> dict[str, Any]:
    """How often the daily forecasting models were right: live forecasts scored against what happened (window
    7, 30, 90 or 365 days) and the long walk-forward backtest, each with a verdict on whether it beats chance."""
    window = min((7, 30, 90, 365), key=lambda w: abs(w - window_days))
    return _run(lambda s: api.forecast_performance(s, window=window, market=market))


APP_GUIDE = {
    "Dashboard (/)": "Market summary for the chosen market, this week's outlook from the 11 agents, latest headlines, "
                     "coming earnings and dividends.",
    "Assistant (/assistant)": "This page: today's briefing, the prediction models and their records, and chat with Mind.",
    "Watchlist (/watchlist)": "Follow stocks (the Watch button on any stock page) and get alerts: earnings and ex-dividend "
                              "dates within a week, unusually big moves, closes outside the model's expected range.",
    "Practice (/practice)": "Pretend-money portfolio (10,000 to start) at real closing prices: buy from any stock page, see "
                            "gains, what a normal day swings each position, and how you compare with buying the index.",
    "Scanner (/scanner)": "Filter stored stocks by signals (unusual moves, most active, RSI, crossovers, 52-week highs...).",
    "News (/news)": "Headlines with each story's stock, its last move and the agents' votes; SEC filings tab for US stocks.",
    "Calendar (/calendar)": "Earnings and ex-dividend dates.",
    "Accuracy (/accuracy)": "How often the daily models were right, live and in backtests.",
    "Stock page (/stock/SYMBOL)": "Price chart, indicators, next-day forecast with a 90% range, agent votes, news, filings.",
    "Markets": "US (S&P 500 and more), UK (FTSE leaders), India (NSE leaders); switch with the market selector.",
    "Data": "End-of-day prices from Yahoo Finance (free, unofficial), updated hourly after each close. Not live.",
}


def app_guide() -> dict[str, Any]:
    """What each page of the MarketMind app does and where to find things. Use it to point the user to a page."""
    return {"pages": APP_GUIDE, "retrieved_at": datetime.now(timezone.utc).isoformat()}


TOOLS = [daily_briefing, stock_summary, company_health, market_map, weekly_outlook, market_overview, search_stocks, stock_analysis, scan_stocks, forecast_report,
         stock_news, latest_headlines, earnings_calendar, model_accuracy, app_guide]
