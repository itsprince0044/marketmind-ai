"""Walk-forward backtest and forecast metrics (shared by backtests and the live accuracy tracker)."""

import numpy as np
import pandas as pd

from app.forecasting.dataset import FEATURE_COLUMNS
from app.forecasting.models import Forecaster

Z90 = 1.645  # two-sided 90% interval


def price_range(close: pd.Series | float, volatility_20d: pd.Series | float):
    """90% interval for the next close from recent volatility, assuming zero drift and normal log returns."""
    half = Z90 * np.asarray(volatility_20d) / 100 / np.sqrt(252)
    return np.asarray(close) * np.exp(-half), np.asarray(close) * np.exp(half)


def walk_forward(data: pd.DataFrame, name: str, min_train_sessions: int = 504, step: int = 21) -> pd.DataFrame:
    """Expanding-window walk-forward: train on dates before the block, predict the next `step` sessions, repeat.

    Leakage check: training rows end at the session BEFORE the first test date. The last training row's
    label (its next-session return) is known at the close of that first test date, which is when the
    first test forecast is made. For horizons longer than one session an embargo gap would be needed.
    """
    data = data.dropna(subset=["target_up"]).sort_values(["date", "symbol"])
    dates = np.sort(data["date"].unique())
    out = []
    for i in range(min_train_sessions, len(dates), step):
        train = data[data["date"] < dates[i]]
        test = data[data["date"].isin(dates[i:i + step])]
        model = Forecaster(name).fit(train, train["target_up"])
        out.append(test.assign(p_up=model.predict(test), train_end=train["date"].max(), train_rows=len(train)))
    if not out:
        return pd.DataFrame()
    preds = pd.concat(out, ignore_index=True)
    low, high = price_range(preds["close"], preds["volatility_20d"])
    actual = preds["close"] * (1 + preds["target_return"] / 100)
    return preds.assign(in_range=(actual >= low) & (actual <= high))


def _core(p: np.ndarray, y: np.ndarray, ret: np.ndarray, in_range: np.ndarray) -> dict:
    n = len(y)
    hit = (p >= 0.5) == (y == 1)
    acc, up_rate = float(hit.mean()), float(y.mean())
    called_up = p >= 0.5
    pc = np.clip(p, 1e-6, 1 - 1e-6)
    return {
        "n": n,
        "accuracy": round(acc, 4),
        "accuracy_ci95": round(1.96 * np.sqrt(acc * (1 - acc) / n), 4),  # ± sampling error
        "up_rate": round(up_rate, 4),
        "naive_accuracy": round(max(up_rate, 1 - up_rate), 4),  # always guessing the more common direction
        "brier": round(float(np.mean((p - y) ** 2)), 5),
        "log_loss": round(float(-np.mean(y * np.log(pc) + (1 - y) * np.log(1 - pc))), 5),
        "precision_up": round(float(y[called_up].mean()), 4) if called_up.any() else None,
        "recall_up": round(float(called_up[y == 1].mean()), 4) if (y == 1).any() else None,
        "share_called_up": round(float(called_up.mean()), 4),
        "range_coverage_90": round(float(np.mean(in_range)), 4),  # should be close to 0.90
        "mae_return_pct": round(float(np.mean(np.abs(ret))), 4),  # error of "tomorrow's close = today's close"
    }


def evaluate(preds: pd.DataFrame, baseline_brier: float | None = None) -> dict:
    """preds needs p_up, target_up, target_return, in_range; optional symbol, sector, volatility_20d, mkt_dist_sma_50."""
    preds = preds.dropna(subset=["target_up"])
    if preds.empty:
        return {"overall": None}
    core = lambda d: _core(d["p_up"].to_numpy(), d["target_up"].to_numpy(), d["target_return"].to_numpy(),
                           d["in_range"].to_numpy(dtype=bool))
    overall = core(preds)
    if baseline_brier:
        overall["brier_skill_vs_base_rate"] = round(1 - overall["brier"] / baseline_brier, 5)

    # calibration: do events forecast at ~X% happen ~X% of the time?
    calibration = []
    if preds["p_up"].nunique() > 1:
        bins = pd.qcut(preds["p_up"], q=min(5, preds["p_up"].nunique()), duplicates="drop")
        for _, g in preds.groupby(bins, observed=True):
            calibration.append({"n": len(g), "mean_forecast": round(float(g["p_up"].mean()), 4),
                                "observed_up_rate": round(float(g["target_up"].mean()), 4)})

    def by(col_values: pd.Series) -> dict:
        return {str(k): {"n": len(g), "accuracy": round(float(((g["p_up"] >= 0.5) == (g["target_up"] == 1)).mean()), 4),
                         "brier": round(float(np.mean((g["p_up"] - g["target_up"]) ** 2)), 5)}
                for k, g in preds.groupby(col_values) if len(g) >= 20}

    regimes = {}
    if "volatility_20d" in preds and preds["volatility_20d"].notna().any():
        med = preds["volatility_20d"].median()  # evaluation-time bucketing only, never a model input
        regimes["volatility"] = by(np.where(preds["volatility_20d"] > med, "high volatility", "low volatility"))
    if "mkt_dist_sma_50" in preds and preds["mkt_dist_sma_50"].notna().any():
        regimes["market_trend"] = by(np.where(preds["mkt_dist_sma_50"] >= 0, "index above SMA 50", "index below SMA 50"))

    return {
        "overall": overall,
        "calibration": calibration,
        "by_symbol": by(preds["symbol"]) if "symbol" in preds else {},
        "by_sector": by(preds["sector"]) if "sector" in preds else {},
        "by_regime": regimes,
    }


def verdict(overall: dict | None) -> dict:
    """Plain-language reliability judgement. Training-set performance never counts: these are out-of-sample."""
    if not overall:
        return {"reliable": False, "reason": "No out-of-sample results yet."}
    skill = overall.get("brier_skill_vs_base_rate")
    edge = overall["accuracy"] - overall["naive_accuracy"]
    if overall["n"] < 250:
        return {"reliable": False, "reason": f"Only {overall['n']} scored forecasts: too few to judge."}
    if skill is not None and skill > 0 and edge > overall["accuracy_ci95"]:
        return {"reliable": True, "reason": f"Beats the base rate out-of-sample (Brier skill {skill:+.4f}, "
                                            f"accuracy {edge * 100:+.1f} pts over always guessing the common direction)."}
    return {"reliable": False, "reason": "Does not beat the base rate by more than sampling error out-of-sample. "
                                         "Treat its probabilities as close to a coin flip."}
