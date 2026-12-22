"""Walk-forward backtest and forecast metrics (shared by backtests and the live accuracy tracker)."""

import numpy as np
import pandas as pd

from app.forecasting.dataset import FEATURE_COLUMNS, HORIZONS, INPUTS, SESSIONS
from app.forecasting.models import Forecaster

Z90 = 1.645  # two-sided 90% interval
# On a results day prices jump far more than recent days suggest: the usual range held only 55 (open to close) and
# 43 (close to close) times in 100 over 2021-2026. These widths make it hold about 90 there too (fitted on those
# same days). shortcut: the 5-day range is not widened, though a report inside the 5 days moves it too.
EARN_WIDEN = {"oc": 2.5, "mv": 2.5, "mvo": 2.5, "1d": 3.8}


def widened(vol: pd.Series, earn_next, horizon: str) -> np.ndarray:
    """Volatility for the 90% range: wider when the company reports that session."""
    earn = np.nan_to_num(np.asarray(earn_next, dtype=float)) if earn_next is not None else 0.0
    return np.asarray(vol, dtype=float) * np.where(earn > 0, EARN_WIDEN.get(horizon, 1.0), 1.0)


def price_range(close: pd.Series | float, volatility_20d: pd.Series | float, sessions: int = 1):
    """90% interval for the close `sessions` ahead from recent volatility, assuming zero drift and normal log returns."""
    half = Z90 * np.asarray(volatility_20d) / 100 * np.sqrt(sessions / 252)
    return np.asarray(close) * np.exp(-half), np.asarray(close) * np.exp(half)


def move_range(volatility: pd.Series | float, sessions: int = 1):
    """The same 90% interval as a % move: (low %, high %)."""
    low, high = price_range(1.0, volatility, sessions)
    return (low - 1) * 100, (high - 1) * 100


def walk_forward(data: pd.DataFrame, name: str, min_train_sessions: int = 504, step: int = 21, horizon: str = "1d",
                 features: list[str] | None = None, train_sessions: int | None = None) -> pd.DataFrame:
    """Walk-forward: train on the `train_sessions` sessions before the block (None = all of them), predict the next
    `step` sessions, repeat.

    Leakage check: training rows end at the session BEFORE the first test date. The last training row's
    label (its next-session return) is known at the close of that first test date, which is when the
    first test forecast is made. Longer horizons (5d) leave a gap: a training row's label must be known by then,
    so training ends `sessions - 1` sessions earlier still.
    Output columns target_up / target_return are the chosen horizon's.
    """
    up, ret, vol = HORIZONS[horizon]
    gap = SESSIONS[horizon] - 1
    data = data.dropna(subset=[up]).sort_values(["date", "symbol"])
    data = data.assign(target_up=data[up], target_return=data[ret])
    dates = np.sort(data["date"].unique())
    out = []
    for i in range(min_train_sessions, len(dates), step):
        train = data[data["date"] < dates[i - gap]]
        if train_sessions:
            train = train[train["date"] >= dates[max(i - gap - train_sessions, 0)]]
        test = data[data["date"].isin(dates[i:i + step])]
        model = Forecaster(name, features or INPUTS.get(horizon, FEATURE_COLUMNS), SESSIONS[horizon]).fit(train, train["target_up"])
        out.append(test.assign(p_up=model.predict(test), train_end=train["date"].max(), train_rows=len(train)))
    if not out:
        return pd.DataFrame()
    preds = pd.concat(out, ignore_index=True)
    low, high = move_range(widened(preds[vol], preds.get("earn_next"), horizon), SESSIONS[horizon])
    return preds.assign(in_range=(preds["target_return"] >= low) & (preds["target_return"] <= high))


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

    if "date" in preds:  # stocks on one day move together: judge luck by days, not by stock-days
        hit = (preds["p_up"] >= 0.5) == (preds["target_up"] == 1)
        common = preds["target_up"] == (1 if overall["up_rate"] >= 0.5 else 0)
        ci = lambda x: round(1.96 * float(np.sqrt((x - x.mean()).groupby(preds["date"]).sum().pow(2).sum())) / len(x), 4)  # noqa: E731
        overall |= {"days": int(preds["date"].nunique()), "accuracy_ci95": ci(hit.astype(float)),
                    "edge_ci95": ci(hit.astype(float) - common.astype(float))}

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
    if "vix" in preds and "mkt_dist_sma_200" in preds and preds["vix"].notna().any():
        regimes["capital_preservation"] = by(np.where(capital_preservation(preds["vix"], preds["mkt_dist_sma_200"]),
                                                      "on", "off"))

    return {
        "overall": overall,
        "calibration": calibration,
        "by_symbol": by(preds["symbol"]) if "symbol" in preds else {},
        "by_sector": by(preds["sector"]) if "sector" in preds else {},
        "by_regime": regimes,
        "by_year": by(pd.to_datetime(preds["date"]).dt.year) if "date" in preds else {},
    }


def capital_preservation(vix, mkt_dist_sma_200):
    """The careful-mode rule: fear index above 30, or the S&P 500 below its 200-day average (a bear-market sign)."""
    return (np.asarray(vix, dtype=float) > 30) | (np.asarray(mkt_dist_sma_200, dtype=float) < 0)


def verdict(overall: dict | None) -> dict:
    """Plain-language reliability judgement. Training-set performance never counts: these are out-of-sample."""
    if not overall:
        return {"reliable": False, "reason": "No out-of-sample results yet."}
    skill = overall.get("brier_skill_vs_base_rate")
    edge = overall["accuracy"] - overall["naive_accuracy"]
    if overall["n"] < 250:
        return {"reliable": False, "reason": f"Only {overall['n']} scored forecasts: too few to judge."}
    if overall.get("days", 30) < 30:
        return {"reliable": False, "reason": f"Only {overall['days']} days checked: too few to judge."}
    if skill is not None and skill > 0 and edge > overall.get("edge_ci95", overall["accuracy_ci95"]):
        return {"reliable": True, "reason": f"Beats the base rate out-of-sample (Brier skill {skill:+.4f}, "
                                            f"accuracy {edge * 100:+.1f} pts over always guessing the common direction)."}
    return {"reliable": False, "reason": "Does not beat the base rate by more than sampling error out-of-sample. "
                                         "Treat its probabilities as close to a coin flip."}
