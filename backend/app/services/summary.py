"""Plain-language end-of-day market summary, built by fixed rules from stored data (no AI, no provider calls).

Daily bars can't say how many people bought or sold (every trade has both a buyer and a seller), so
"buying vs selling" is shown as trading value in rising vs falling stocks, and "interest" as relative volume.
"""

from datetime import datetime

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.forecasting.evaluation import verdict
from app.forecasting.service import latest_backtests, primary_model
from app.markets import MARKETS
from app.models import Instrument, Prediction
from app.services.scanner import SIGNALS, latest_snapshot, scan

WATCH = ["near_52w_high", "near_52w_low", "rsi_overbought", "rsi_oversold", "golden_cross", "death_cross",
         "macd_bullish_cross", "macd_bearish_cross"]


def _move(row) -> dict:
    return {"symbol": row["symbol"], "close": row["close"], "change_pct": row["change_pct"],
            "relative_volume": row["relative_volume"], "dollar_volume": row["dollar_volume"], "date": row["date"]}


def index_proxies(market: str) -> list[str]:
    return [MARKETS[market].index_proxy] + (["QQQ"] if market == "US" else [])


def headline(adv: int, dec: int, up_share: float | None, leader: dict | None) -> str:
    n = adv + dec
    if n == 0:
        return "No price changes to summarise."
    lead = f", led by {leader['symbol']} {leader['change_pct']:+.1f}%" if leader else ""
    if adv > dec and up_share is not None and up_share < 0.5:
        return f"Mixed day: {adv} of {n} stocks rose, but more money traded in falling stocks{lead}."
    if dec > adv and up_share is not None and up_share > 0.5:
        return f"Mixed day: {dec} of {n} stocks fell, but more money traded in rising stocks{lead}."
    if adv == dec:
        return f"Flat day: as many stocks rose as fell ({adv} each){lead}."
    word = "rose" if adv > dec else "fell"
    share = max(adv, dec) / n
    tone = "Broad" if share >= 0.7 else "Most stocks"
    if tone == "Broad":
        return f"Broad {'gains' if adv > dec else 'losses'}: {max(adv, dec)} of {n} stocks {word}{lead}."
    return f"{tone} {word}: {max(adv, dec)} of {n}{lead}."


def market_summary(session: Session, now: datetime, market: str = "US") -> dict:
    full = scan(session, now, market, limit=0)  # for the expected session and stale list only
    out = {"market": market, "session": full["expected_session"], "calendar_warning": full.get("calendar_warning"),
           "stale_symbols": full["stale_symbols"], "data_source": MARKETS[market].data_source,
           "basis": "Stocks stored in MarketMind for this market, not the whole exchange."}
    proxies = index_proxies(market)
    every = latest_snapshot(session, market, now)  # indexes shown even if stale, flagged by date
    snap = every[every["date"] == full["expected_session"]] if not every.empty else every
    out["indexes"] = [_move(r) | {"name": MARKETS[market].index_name if r["symbol"] == proxies[0] else "Nasdaq-100 ETF",
                                  "is_current": r["date"] == full["expected_session"]}
                      for _, r in every[every["symbol"].isin(proxies)].sort_values(
                          "symbol", key=lambda c: c.map(proxies.index)).iterrows()] if not every.empty else []

    stocks = snap[~snap["symbol"].isin(proxies)] if not snap.empty else snap
    if stocks.empty:
        return out | {"headline": "No current data to summarise yet.", "stocks": 0}

    up, down = stocks[stocks["change_pct"] > 0], stocks[stocks["change_pct"] < 0]
    up_value, down_value = float(up["dollar_volume"].sum()), float(down["dollar_volume"].sum())
    traded = up_value + down_value
    up_share = up_value / traded if traded else None
    by_change = stocks.sort_values("change_pct", ascending=False)
    # the move that explains the day: the biggest mover on the side that carried more money
    heavy = (down if up_share is not None and up_share < 0.5 else up).sort_values("dollar_volume", ascending=False)

    watch = []
    for name in WATCH:
        hits = stocks[SIGNALS[name].where(stocks).fillna(False).astype(bool)]
        if not hits.empty:
            watch.append({"signal": name, "description": SIGNALS[name].description, "symbols": sorted(hits["symbol"])})

    return out | {
        "headline": headline(len(up), len(down), up_share, _move(heavy.iloc[0]) if not heavy.empty else None),
        "stocks": len(stocks),
        "breadth": {"advancers": len(up), "decliners": len(down), "unchanged": len(stocks) - len(up) - len(down)},
        "value_flow": {"rising_value": up_value, "falling_value": down_value, "rising_share": up_share,
                       "note": "Trading value (close x volume) in stocks that rose vs fell. Not a count of buyers "
                               "and sellers: every trade has one of each."},
        "gainers": [_move(r) for _, r in by_change.head(3).iterrows() if r["change_pct"] > 0],
        "losers": [_move(r) for _, r in by_change.iloc[::-1].head(3).iterrows() if r["change_pct"] < 0],
        "attention": [_move(r) for _, r in stocks.sort_values("relative_volume", ascending=False).head(3).iterrows()],
        "most_traded": [_move(r) for _, r in stocks.sort_values("dollar_volume", ascending=False).head(3).iterrows()],
        "watch": watch,
        "outlook": outlook(session, market, full["expected_session"]),
        "other_markets": [other_market(every_m, m, now) for m in MARKETS if m != market
                          for every_m in [latest_snapshot(session, m, now)]],
    }


def outlook(session: Session, market: str, as_of) -> dict | None:
    """Direction calls of the primary model for the next session, with its out-of-sample verdict."""
    backtests = latest_backtests(session, market)
    model = primary_model(backtests)
    rows = session.execute(
        select(Prediction.p_up).join(Instrument).where(
            Instrument.market == market, Prediction.model_version == model, Prediction.as_of_session == as_of,
            Instrument.symbol.not_in(index_proxies(market)))  # same stocks as the breadth numbers
    ).scalars().all()
    if not rows:
        return None
    target = session.scalar(select(func.max(Prediction.target_session)).join(Instrument).where(
        Instrument.market == market, Prediction.as_of_session == as_of))
    return {"model": model, "target_session": target, "forecasts": len(rows),
            "lean_up": sum(p > 0.5 for p in rows), "lean_down": sum(p < 0.5 for p in rows),
            "verdict": verdict((backtests.get(model) or {}).get("overall"))}


def other_market(snap: pd.DataFrame, market: str, now: datetime) -> dict:
    m = MARKETS[market]
    row = snap[snap["symbol"] == m.index_proxy] if not snap.empty else snap
    base = {"market": market, "name": m.name, "index_proxy": m.index_proxy}
    return base | (_move(row.iloc[0]) if not row.empty else {"close": None, "change_pct": None, "date": None})
