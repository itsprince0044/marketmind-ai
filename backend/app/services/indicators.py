"""Basic per-bar indicators. Input must already be validated and sorted ascending by date."""

import pandas as pd

from app.services.validation import DailyBar


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    # Wilder's smoothing via ewm(alpha=1/period); first value seeds the average rather than an SMA,
    # so the first ~period*3 values differ slightly from some charting tools, then converge.
    delta = close.diff()
    avg_gain = delta.clip(lower=0).ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    return 100 - 100 / (1 + avg_gain / avg_loss)


def compute_indicators(bars: list[DailyBar]) -> list[dict]:
    if not bars:
        return []
    df = pd.DataFrame([b.model_dump() for b in bars])
    df["change"] = df["close"].diff()
    df["change_pct"] = df["close"].pct_change() * 100
    df["sma_20"] = df["close"].rolling(20).mean()
    df["sma_50"] = df["close"].rolling(50).mean()
    df["rsi_14"] = rsi(df["close"])
    # average of the 20 sessions BEFORE this one, so today's volume isn't compared with itself
    df["avg_volume_20"] = df["volume"].shift(1).rolling(20).mean()
    df["relative_volume"] = df["volume"] / df["avg_volume_20"]
    # 52-week range needs a full 252 sessions; shorter history stays null rather than misleading
    df["high_52w"] = df["high"].rolling(252).max()
    df["low_52w"] = df["low"].rolling(252).min()

    # NaN/inf (not enough history, zero average) -> null in JSON
    df = df.replace([float("inf"), float("-inf")], float("nan")).round(4)
    return df.astype(object).where(df.notna(), None).to_dict(orient="records")
