"""Stock scanner over stored daily bars: latest indicators per symbol, then signal + filters + sort."""

import threading
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import IngestionRun, Instrument, PriceBar
from app.services.indicators import add_indicators, to_records
from app.markets import MARKETS
from app.services.validation import CalendarCoverageError, last_completed_session

HISTORY_DAYS = 450  # calendar days loaded per symbol: enough for SMA 200 and the 52-week range

Pred = Callable[[pd.DataFrame], pd.Series]


@dataclass(frozen=True)
class Signal:
    description: str
    sort: str
    ascending: bool = False
    where: Pred | None = None


SIGNALS: dict[str, Signal] = {
    "gainers": Signal("Largest % gain on the latest session", "change_pct"),
    "losers": Signal("Largest % loss on the latest session", "change_pct", True),
    "most_active": Signal("Highest dollar volume (close x volume)", "dollar_volume"),
    "unusual_volume": Signal(
        "Volume at least 2x its prior 20-session average. Shows unusual activity, "
        "NOT whether buyers or sellers dominated.", "relative_volume", where=lambda d: d.relative_volume >= 2),
    "near_52w_high": Signal("Close within 3% of the 52-week high", "pct_from_52w_high",
                            where=lambda d: d.pct_from_52w_high >= -3),
    "near_52w_low": Signal("Close within 3% of the 52-week low", "pct_from_52w_low", True,
                           where=lambda d: d.pct_from_52w_low <= 3),
    "rsi_overbought": Signal("RSI(14) at or above 70", "rsi_14", where=lambda d: d.rsi_14 >= 70),
    "rsi_oversold": Signal("RSI(14) at or below 30", "rsi_14", True, where=lambda d: d.rsi_14 <= 30),
    "macd_bullish_cross": Signal("MACD crossed above its signal line on the latest session", "macd_hist",
                                 where=lambda d: d.macd_cross == 1),
    "macd_bearish_cross": Signal("MACD crossed below its signal line on the latest session", "macd_hist", True,
                                 where=lambda d: d.macd_cross == -1),
    "sma_20_50_bullish_cross": Signal("SMA 20 crossed above SMA 50", "change_pct", where=lambda d: d.sma_20_50_cross == 1),
    "sma_20_50_bearish_cross": Signal("SMA 20 crossed below SMA 50", "change_pct", True,
                                      where=lambda d: d.sma_20_50_cross == -1),
    "golden_cross": Signal("SMA 50 crossed above SMA 200", "change_pct", where=lambda d: d.sma_50_200_cross == 1),
    "death_cross": Signal("SMA 50 crossed below SMA 200", "change_pct", True, where=lambda d: d.sma_50_200_cross == -1),
    "bullish_momentum": Signal("Above SMA 50 with a positive 20-session return", "return_20d",
                               where=lambda d: (d.close > d.sma_50) & (d.return_20d > 0)),
    "bearish_momentum": Signal("Below SMA 50 with a negative 20-session return", "return_20d", True,
                               where=lambda d: (d.close < d.sma_50) & (d.return_20d < 0)),
    "high_volatility": Signal("Highest 20-session annualised volatility", "volatility_20d"),
    "unusual_move": Signal("Latest move at least 3x the typical daily move of the prior 60 sessions",
                           "abs_change_zscore", where=lambda d: d.abs_change_zscore >= 3),
}

OUTPUT_COLUMNS = [
    "symbol", "exchange", "date", "close", "change_pct", "volume", "dollar_volume", "avg_volume_20",
    "relative_volume", "rsi_14", "macd", "macd_signal", "macd_hist", "sma_20", "sma_50", "sma_200",
    "return_20d", "volatility_20d", "change_zscore", "high_52w", "low_52w", "pct_from_52w_high", "pct_from_52w_low",
]
SORTABLE = [c for c in OUTPUT_COLUMNS if c not in ("symbol", "exchange", "date")] + ["abs_change_zscore"]


@dataclass
class Filters:
    min_price: float | None = None
    max_price: float | None = None
    min_volume: float | None = None
    min_avg_volume: float | None = None
    min_relative_volume: float | None = None
    min_rsi: float | None = None
    max_rsi: float | None = None
    min_change_pct: float | None = None
    max_change_pct: float | None = None


FILTER_COLUMNS = {  # filter field -> (column, is_minimum)
    "min_price": ("close", True), "max_price": ("close", False),
    "min_volume": ("volume", True), "min_avg_volume": ("avg_volume_20", True),
    "min_relative_volume": ("relative_volume", True),
    "min_rsi": ("rsi_14", True), "max_rsi": ("rsi_14", False),
    "min_change_pct": ("change_pct", True), "max_change_pct": ("change_pct", False),
}


_snapshots: dict[str, tuple[tuple, pd.DataFrame]] = {}  # market -> (version, snapshot)
_locks = defaultdict(threading.Lock)


def latest_snapshot(session: Session, market: str, now: datetime) -> pd.DataFrame:
    """One row per symbol: its latest stored bar with indicators. Cached until the next price ingestion
    for the market (~5 ms per symbol to rebuild: 2.5 s for the S&P 500)."""
    # shortcut: in-process cache; bars changed outside ingestion (manual SQL) need an API restart to show
    version = session.execute(
        select(IngestionRun.id, IngestionRun.finished_at).where(
            IngestionRun.market == market, IngestionRun.mode.in_(("full", "incremental", "full_refetch")))
        .order_by(IngestionRun.id.desc()).limit(1)).first()
    version = tuple(version) if version else None
    with _locks[market]:  # parallel dashboard requests wait for one rebuild instead of each doing it
        hit = _snapshots.get(market)
        if hit is None or hit[0] != version:
            hit = _snapshots[market] = (version, _build_snapshot(session, market))
    return hit[1].copy()


def _build_snapshot(session: Session, market: str) -> pd.DataFrame:
    cols = [Instrument.symbol, Instrument.exchange, PriceBar.session_date, PriceBar.open, PriceBar.high,
            PriceBar.low, PriceBar.close, PriceBar.volume]
    # window is relative to each symbol's own latest bar, so very stale symbols still appear (flagged stale)
    last = (select(PriceBar.instrument_id, func.max(PriceBar.session_date).label("last_date"))
            .group_by(PriceBar.instrument_id).subquery())
    rows = session.execute(
        select(*cols).join(PriceBar, PriceBar.instrument_id == Instrument.id)
        .join(last, last.c.instrument_id == Instrument.id)
        .where(Instrument.market == market, PriceBar.session_date >= last.c.last_date - HISTORY_DAYS)
        .order_by(Instrument.symbol, PriceBar.session_date)
    ).all()
    df = pd.DataFrame(rows, columns=["symbol", "exchange", "date", "open", "high", "low", "close", "volume"])
    if df.empty:
        return df
    snap = pd.DataFrame([add_indicators(g).iloc[-1] for _, g in df.groupby("symbol")])
    snap["dollar_volume"] = snap["close"] * snap["volume"]
    snap["abs_change_zscore"] = snap["change_zscore"].abs()
    return snap


def scan(
    session: Session,
    now: datetime,
    market: str = "US",
    signal: str | None = None,
    filters: Filters = Filters(),
    sort: str | None = None,
    ascending: bool | None = None,
    limit: int = 50,
    include_stale: bool = False,
) -> dict:
    sig = SIGNALS[signal] if signal else None
    try:
        expected, warning = last_completed_session(MARKETS[market].calendar, now), None
    except CalendarCoverageError as exc:  # can't know the latest session, so nothing can be shown as current
        expected, warning = None, str(exc)
    snap = latest_snapshot(session, market, now)

    stale: list[str] = []
    if not snap.empty:
        snap["is_stale"] = True if expected is None else snap["date"] < expected
        stale = sorted(snap.loc[snap["is_stale"], "symbol"])
        if not include_stale:
            snap = snap[~snap["is_stale"]]

    scanned = len(snap)
    if not snap.empty:
        if sig and sig.where:
            snap = snap[sig.where(snap).fillna(False).astype(bool)]
        for field, (col, is_min) in FILTER_COLUMNS.items():
            value = getattr(filters, field)
            if value is not None:
                snap = snap[snap[col] >= value] if is_min else snap[snap[col] <= value]
        sort_col = sort or (sig.sort if sig else "change_pct")
        asc = ascending if ascending is not None else (sig.ascending if sig else False)
        snap = snap.sort_values(sort_col, ascending=asc, na_position="last")
    matches = len(snap)
    snap = snap.head(limit)

    return {
        "market": market,
        "signal": signal,
        "signal_description": sig.description if sig else None,
        "expected_session": expected,
        "calendar_warning": warning,
        "symbols_scanned": scanned,
        "stale_symbols": stale,
        "matches": matches,
        "results": to_records(snap[OUTPUT_COLUMNS + ["is_stale"]]) if not snap.empty else [],
    }
