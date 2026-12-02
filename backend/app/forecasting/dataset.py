"""Feature/target dataset for next-session forecasts.

Row for (symbol, date t): features use only bars up to and including t (all indicators are
backward-looking rolling windows). Target: return from close t to close t+1, where t+1 must be the
very next exchange session. A forecast for row t is made after the close of t, before t+1 opens.
"""

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.markets import MARKETS
from app.models import CompanyProfile, Instrument, PriceBar
from app.services.indicators import add_indicators
from app.services.validation import get_calendar

WARMUP = 252  # sessions dropped per symbol so every feature (incl. 52-week range) is defined

FEATURES = {  # name -> readable label
    "ret_1d": "Last session return (%)",
    "ret_5d": "5-session return (%)",
    "ret_20d": "20-session return (%)",
    "rsi_14": "RSI 14",
    "macd_hist_pct": "MACD histogram (% of price)",
    "dist_sma_20": "Distance from SMA 20 (%)",
    "dist_sma_50": "Distance from SMA 50 (%)",
    "dist_sma_200": "Distance from SMA 200 (%)",
    "relative_volume": "Relative volume",
    "volatility_20d": "20-day volatility (ann. %)",
    "change_zscore": "Last move vs typical (σ)",
    "pct_from_52w_high": "Distance from 52-week high (%)",
    "pct_from_52w_low": "Distance from 52-week low (%)",
    "mkt_ret_1d": "Market index last session return (%)",
    "mkt_ret_5d": "Market index 5-session return (%)",
    "mkt_dist_sma_50": "Market index distance from SMA 50 (%)",
}
FEATURE_COLUMNS = list(FEATURES)


def symbol_features(bars: pd.DataFrame, calendar_code: str = "XNYS") -> pd.DataFrame:
    """bars: date, open, high, low, close, volume for one symbol, oldest first."""
    d = add_indicators(bars).reset_index(drop=True)
    f = pd.DataFrame({"date": d["date"], "close": d["close"]})
    f["ret_1d"] = d["change_pct"]
    f["ret_5d"] = d["close"].pct_change(5) * 100
    f["ret_20d"] = d["return_20d"]
    f["rsi_14"] = d["rsi_14"]
    f["macd_hist_pct"] = d["macd_hist"] / d["close"] * 100
    for n in (20, 50, 200):
        f[f"dist_sma_{n}"] = (d["close"] / d[f"sma_{n}"] - 1) * 100
    for col in ("relative_volume", "volatility_20d", "change_zscore", "pct_from_52w_high", "pct_from_52w_low"):
        f[col] = d[col]

    # target: next stored bar, only if it is the next exchange session (a gap would mix horizons)
    cal = get_calendar(calendar_code)
    next_date, next_close = d["date"].shift(-1), d["close"].shift(-1)
    sessions = cal.sessions_in_range(pd.Timestamp(d["date"].iloc[0]), pd.Timestamp(d["date"].iloc[-1]))
    expected_next = dict(zip((s.date() for s in sessions[:-1]), (s.date() for s in sessions[1:])))
    valid = [n == expected_next.get(t) for t, n in zip(d["date"], next_date)]
    f["target_return"] = ((next_close / d["close"] - 1) * 100).where(valid)
    f["target_up"] = (f["target_return"] > 0).astype(float).where(f["target_return"].notna())
    return f


def market_features(bars: pd.DataFrame) -> pd.DataFrame:
    d = add_indicators(bars)
    return pd.DataFrame({
        "date": d["date"],
        "mkt_ret_1d": d["change_pct"],
        "mkt_ret_5d": d["close"].pct_change(5) * 100,
        "mkt_dist_sma_50": (d["close"] / d["sma_50"] - 1) * 100,
    })


def load_dataset(session: Session, market: str = "US") -> pd.DataFrame:
    """All symbols in `market` with enough history. Columns: symbol, sector, date, close, features, targets."""
    rows = session.execute(
        select(Instrument.symbol, Instrument.calendar_code, CompanyProfile.sic_description, PriceBar.session_date,
               PriceBar.open, PriceBar.high, PriceBar.low, PriceBar.close, PriceBar.volume)
        .join(PriceBar, PriceBar.instrument_id == Instrument.id)
        .outerjoin(CompanyProfile, CompanyProfile.instrument_id == Instrument.id)
        .where(Instrument.market == market)
        .order_by(Instrument.symbol, PriceBar.session_date)
    ).all()
    raw = pd.DataFrame(rows, columns=["symbol", "calendar", "sector", "date", "open", "high", "low", "close", "volume"])
    if raw.empty:
        return pd.DataFrame(columns=["symbol", "sector", "date", "close", *FEATURE_COLUMNS, "target_return", "target_up"])

    mkt = raw[raw["symbol"] == MARKETS[market].index_proxy]  # SPY for the US, ISF for the UK, ...
    mkt_f = market_features(mkt.reset_index(drop=True)) if len(mkt) > 50 else None
    frames = []
    for symbol, g in raw.groupby("symbol"):
        if len(g) <= WARMUP + 20:
            continue
        f = symbol_features(g.reset_index(drop=True), g["calendar"].iloc[0]).iloc[WARMUP:]
        f = f.merge(mkt_f, on="date", how="left") if mkt_f is not None else f.assign(
            mkt_ret_1d=np.nan, mkt_ret_5d=np.nan, mkt_dist_sma_50=np.nan)
        frames.append(f.assign(symbol=symbol, sector=g["sector"].iloc[0] or "Unknown"))
    if not frames:
        return pd.DataFrame(columns=["symbol", "sector", "date", "close", *FEATURE_COLUMNS, "target_return", "target_up"])
    out = pd.concat(frames, ignore_index=True)
    out[FEATURE_COLUMNS] = out[FEATURE_COLUMNS].replace([np.inf, -np.inf], np.nan)
    return out[["symbol", "sector", "date", "close", *FEATURE_COLUMNS, "target_return", "target_up"]]
