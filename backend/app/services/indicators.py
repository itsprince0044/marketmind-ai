"""Per-bar indicators. Input must already be validated and sorted ascending by date."""

import numpy as np
import pandas as pd

from app.services.validation import DailyBar


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    # Wilder's smoothing via ewm(alpha=1/period); first value seeds the average rather than an SMA,
    # so the first ~period*3 values differ slightly from some charting tools, then converge.
    delta = close.diff()
    avg_gain = delta.clip(lower=0).ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    return 100 - 100 / (1 + avg_gain / avg_loss)


def cross(fast: pd.Series, slow: pd.Series) -> pd.Series:
    """+1 on the bar where fast moves above slow, -1 where it moves below, 0 otherwise (None if unknown)."""
    above = (fast > slow).where(fast.notna() & slow.notna())
    prev = above.shift(1)
    out = pd.Series(0.0, index=fast.index)
    out[(above == 1) & (prev == 0)] = 1
    out[(above == 0) & (prev == 1)] = -1
    return out.where(above.notna() & prev.notna())


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """df needs open/high/low/close/volume columns for ONE instrument, oldest first."""
    df = df.copy()
    close = df["close"]
    df["change"] = close.diff()
    df["change_pct"] = close.pct_change() * 100
    df["return_20d"] = close.pct_change(20) * 100
    for n in (20, 50, 200):
        df[f"sma_{n}"] = close.rolling(n).mean()
    df["rsi_14"] = rsi(close)

    ema12 = close.ewm(span=12, adjust=False, min_periods=12).mean()
    ema26 = close.ewm(span=26, adjust=False, min_periods=26).mean()
    df["macd"] = ema12 - ema26
    df["macd_signal"] = df["macd"].ewm(span=9, adjust=False, min_periods=9).mean()
    df["macd_hist"] = df["macd"] - df["macd_signal"]
    df["macd_cross"] = cross(df["macd"], df["macd_signal"])
    df["sma_20_50_cross"] = cross(df["sma_20"], df["sma_50"])
    df["sma_50_200_cross"] = cross(df["sma_50"], df["sma_200"])  # +1 golden cross, -1 death cross

    # average of the 20 sessions BEFORE this one, so today's volume isn't compared with itself
    df["avg_volume_20"] = df["volume"].shift(1).rolling(20).mean()
    df["relative_volume"] = df["volume"] / df["avg_volume_20"]

    log_ret = np.log(close).diff()
    df["volatility_20d"] = log_ret.rolling(20).std() * np.sqrt(252) * 100  # annualised, %
    # today's move in units of the previous 60 sessions' typical daily move
    typical = df["change_pct"].shift(1).rolling(60).std()
    # near-zero spread is floating-point noise (constant moves), not a meaningful baseline
    df["change_zscore"] = df["change_pct"] / typical.where(typical > 1e-6)

    # 52-week range needs a full 252 sessions; shorter history stays null rather than misleading
    df["high_52w"] = df["high"].rolling(252).max()
    df["low_52w"] = df["low"].rolling(252).min()
    df["pct_from_52w_high"] = (close / df["high_52w"] - 1) * 100
    df["pct_from_52w_low"] = (close / df["low_52w"] - 1) * 100
    return df.replace([np.inf, -np.inf], np.nan)


def to_records(df: pd.DataFrame) -> list[dict]:
    """NaN -> None so JSON shows null for 'not enough history'."""
    df = df.round(4)
    return df.astype(object).where(df.notna(), None).to_dict(orient="records")


def compute_indicators(bars: list[DailyBar]) -> list[dict]:
    if not bars:
        return []
    return to_records(add_indicators(pd.DataFrame([b.model_dump() for b in bars])))
