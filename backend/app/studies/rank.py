"""Phase 1 study: can a model rank S&P 500 stocks by their chance to beat the market over the next week?

    python -m app.studies.rank fetch        # one-off: prices for former index members (research cache)
    python -m app.studies.rank run          # the study; writes research_cache/rank_results.json

Question: each week, score every stock that is in the S&P 500 *on that date*, hold the top 10 for 5
sessions, and compare with SPY. Honest-test rules:
  - point-in-time membership (no survivorship bias), former members included when Yahoo still has them;
  - walk-forward by year: each test year's model is trained only on data ending >= 2 weeks before it;
  - one decision per week (no overlapping holding periods); trading costs charged on turnover;
  - compared with simple baselines (12-1 month momentum, 1-week reversal, random);
  - the pass/fail gate below is fixed before the results are seen.
"""

import argparse
import json
import logging
import sys
import time
from datetime import date

import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier
from sqlalchemy.orm import Session

from app.db import get_engine
from app.forecasting.dataset import FEATURE_COLUMNS, WARMUP, market_features, symbol_features
from app.studies.universe import CACHE, fetch_former_members, load_bars, membership

log = logging.getLogger(__name__)

HORIZON = 5  # sessions held (one week)
TOP_K = 10
COST_PER_SIDE = 0.10  # % per buy or sell: commission-free broker spread + slippage on large caps, conservative
FIRST_TEST_YEAR = 2012  # leaves 2008-2011 as the first training window (features need a year of warm-up)
EMBARGO_DAYS = 14  # gap between the end of training data and the test year (targets look 5 sessions ahead)
STOCK_FEATURES = [c for c in FEATURE_COLUMNS if not c.startswith("mkt_")] + ["mom_12_1", "ret_60d"]
MARKET_FEATURES = ["mkt_ret_1d", "mkt_ret_5d", "mkt_dist_sma_50"]
MODEL_FEATURES = [f"r_{c}" for c in STOCK_FEATURES] + MARKET_FEATURES

# Fixed before running. The "strongest outlook" section ships only if the model's top 10 passes ALL of these.
GATE = {
    "net_weekly_excess_gt": 0.0,  # top 10 beats SPY on average after costs...
    "t_stat_ge": 2.0,  # ...clearly enough that it is unlikely to be luck
    "share_of_years_positive_ge": 0.6,  # ...in most years, not one lucky stretch
    "pick_hit_rate_ge": 0.52,  # ...and a pick beats SPY more often than not
    "beats_best_baseline": True,  # ...and the model adds something over a one-line rule
}


def build_dataset(bars: pd.DataFrame, point_in_time: bool = True, horizon: int = HORIZON,
                  members: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per (symbol, date) while the symbol is in the index: rank features + `horizon`-session excess return."""
    spy = bars[bars["symbol"] == "SPY"].reset_index(drop=True)
    mkt = market_features(spy)
    spy_close = spy.set_index("date")["close"]
    spy_fwd = (spy_close.shift(-horizon) / spy_close - 1) * 100

    frames = []
    for symbol, g in bars.groupby("symbol", sort=False):
        if symbol in ("SPY", "QQQ") or len(g) < WARMUP + 40:
            continue
        g = g.reset_index(drop=True)
        f = symbol_features(g, "XNYS").drop(columns=["target_return", "target_up"])
        c = g["close"]
        f["mom_12_1"] = (c.shift(21) / c.shift(252) - 1) * 100  # 12-month momentum, skipping the last month
        f["ret_60d"] = c.pct_change(60) * 100
        f["fwd"] = (c.shift(-horizon) / c - 1) * 100
        gap = (pd.to_datetime(g["date"].shift(-horizon)) - pd.to_datetime(g["date"])).dt.days
        f.loc[gap > horizon * 2, "fwd"] = np.nan  # a hole in the data (halt, delisting) would mix horizons
        frames.append(f.iloc[WARMUP:].assign(symbol=symbol))
    d = pd.concat(frames, ignore_index=True).merge(mkt, on="date", how="left")
    d["excess"] = d["fwd"] - d["date"].map(spy_fwd)
    d = d.replace([np.inf, -np.inf], np.nan)

    m = membership() if members is None else members
    if point_in_time:
        d = d.merge(m[["ticker", "start", "end"]], left_on="symbol", right_on="ticker")
        d = d[(d["date"] >= d["start"]) & (d["date"] < d["end"])].drop(columns=["ticker", "start", "end"])
    else:  # the biased version, for comparison: today's members, as if they'd always been in the index
        today = set(m.loc[m["end"] > date.today(), "ticker"])
        d = d[d["symbol"].isin(today)]
    d["date"] = pd.to_datetime(d["date"])

    ranks = d.groupby("date")[STOCK_FEATURES].rank(pct=True)  # cross-sectional: where it stands vs today's peers
    d[[f"r_{c}" for c in STOCK_FEATURES]] = ranks.to_numpy(dtype="float32")
    return d.drop_duplicates(["symbol", "date"]).reset_index(drop=True)


def make_model() -> LGBMClassifier:
    """The one model setting every study (and the forward test) uses; never tuned on test years."""
    return LGBMClassifier(n_estimators=300, learning_rate=0.03, num_leaves=31, min_child_samples=300,
                          subsample=0.8, subsample_freq=1, colsample_bytree=0.8, reg_lambda=1.0,
                          random_state=0, verbose=-1)


def walk_forward(d: pd.DataFrame, horizon: int = HORIZON, features: list[str] = MODEL_FEATURES,
                 out: str = "p", step: int | None = None) -> pd.DataFrame:
    """Adds column p: each year's scores come from a model trained only on earlier years."""
    d = d.copy()
    d[out] = np.nan
    last_year = d["date"].dt.year.max()
    for year in range(FIRST_TEST_YEAR, last_year + 1):
        # the gap must outlast the target window, or the last training targets would peek into the test year
        cutoff = pd.Timestamp(year, 1, 1) - pd.Timedelta(days=max(EMBARGO_DAYS, horizon * 2))
        train = d[(d["date"] < cutoff) & d["excess"].notna()]
        weekly = np.sort(train["date"].unique())[::step or horizon]  # one row per target window: less overlap
        train = train[train["date"].isin(weekly)]
        model = make_model()
        t0 = time.time()
        model.fit(train[features], (train["excess"] > 0).astype(int))
        test = d["date"].dt.year == year
        d.loc[test, out] = model.predict_proba(d.loc[test, features])[:, 1]
        log.info("year %s: trained on %s rows in %.0fs", year, len(train), time.time() - t0)
    return d


def weekly_portfolios(d: pd.DataFrame, score: str, k: int = TOP_K) -> pd.DataFrame:
    """One rebalance every HORIZON sessions: top-k and bottom-k by `score`, their excess returns, turnover cost."""
    test = d[(d["date"].dt.year >= FIRST_TEST_YEAR) & d["excess"].notna() & d[score].notna()]
    rebalance = set(np.sort(test["date"].unique())[::HORIZON])
    rows, prev_top = [], set()
    for t, g in test[test["date"].isin(rebalance)].groupby("date"):
        g = g.sort_values(score)
        top, bottom = g.tail(k), g.head(k)
        n = max(1, len(g) // 10)
        top_set = set(top["symbol"])
        turnover = 1.0 if not prev_top else 1 - len(top_set & prev_top) / k
        prev_top = top_set
        rows.append({
            "date": t, "n": len(g),
            "top": top["excess"].mean(), "bottom": bottom["excess"].mean(),
            "top_net": top["excess"].mean() - turnover * 2 * COST_PER_SIDE,
            "top_hit": (top["excess"] > 0).mean(), "bottom_hit": (bottom["excess"] < 0).mean(),
            "decile_spread": g.tail(n)["excess"].mean() - g.head(n)["excess"].mean(),
            "ic": g[score].corr(g["excess"], method="spearman"),
            "turnover": turnover, "top_p": top["p"].mean() if "p" in g else np.nan,
        })
    return pd.DataFrame(rows)


def tstat(x: pd.Series) -> float:
    x = x.dropna()
    return float(x.mean() / x.std(ddof=1) * np.sqrt(len(x))) if len(x) > 2 and x.std() > 0 else 0.0


def summarize(w: pd.DataFrame) -> dict:
    by_year = w.groupby(w["date"].dt.year)["top_net"].mean()
    return {
        "weeks": len(w), "avg_universe": round(w["n"].mean(), 1),
        "top_weekly_excess_gross_pct": round(w["top"].mean(), 4),
        "top_weekly_excess_net_pct": round(w["top_net"].mean(), 4),
        "top_net_t_stat": round(tstat(w["top_net"]), 2),
        "top_net_annualized_pct": round(w["top_net"].mean() * 52, 2),
        "top_weeks_beating_spy": round((w["top_net"] > 0).mean(), 4),
        "pick_hit_rate": round(w["top_hit"].mean(), 4),
        "bottom_weekly_excess_pct": round(w["bottom"].mean(), 4),
        "bottom_pick_miss_rate": round(w["bottom_hit"].mean(), 4),
        "decile_spread_pct": round(w["decile_spread"].mean(), 4),
        "decile_spread_t_stat": round(tstat(w["decile_spread"]), 2),
        "mean_ic": round(w["ic"].mean(), 4), "ic_t_stat": round(tstat(w["ic"]), 2),
        "avg_turnover": round(w["turnover"].mean(), 3),
        "share_of_years_positive": round((by_year > 0).mean(), 3),
        "net_by_year_pct": {int(y): round(v, 3) for y, v in by_year.items()},
    }


def calibration(d: pd.DataFrame) -> list[dict]:
    t = d[(d["date"].dt.year >= FIRST_TEST_YEAR) & d["excess"].notna() & d["p"].notna()]
    bins = pd.cut(t["p"], [0, 0.4, 0.45, 0.48, 0.5, 0.52, 0.55, 0.6, 1])
    g = t.groupby(bins, observed=True)
    return [{"p_range": str(b), "rows": int(len(x)), "avg_p": round(x["p"].mean(), 4),
             "actual_beat_rate": round((x["excess"] > 0).mean(), 4)} for b, x in g]


def confidence_gate(w: pd.DataFrame) -> list[dict]:
    """Would only publishing on high-confidence weeks help? Weeks bucketed by the top 10's average probability."""
    out = []
    for q in (0.0, 0.5, 0.75, 0.9):
        cut = w["top_p"].quantile(q)
        s = w[w["top_p"] >= cut]
        out.append({"weeks_kept": f"top {round((1 - q) * 100)}%", "min_avg_p": round(cut, 4), "weeks": len(s),
                    "top_net_pct": round(s["top_net"].mean(), 4), "t_stat": round(tstat(s["top_net"]), 2),
                    "pick_hit_rate": round(s["top_hit"].mean(), 4)})
    return out


def gate(model: dict, best_baseline_net: float) -> dict:
    checks = {
        "net_weekly_excess_gt": model["top_weekly_excess_net_pct"] > GATE["net_weekly_excess_gt"],
        "t_stat_ge": model["top_net_t_stat"] >= GATE["t_stat_ge"],
        "share_of_years_positive_ge": model["share_of_years_positive"] >= GATE["share_of_years_positive_ge"],
        "pick_hit_rate_ge": model["pick_hit_rate"] >= GATE["pick_hit_rate_ge"],
        "beats_best_baseline": model["top_weekly_excess_net_pct"] > best_baseline_net,
    }
    return {"checks": checks, "passed": all(checks.values())}


def run(session: Session) -> dict:
    t0 = time.time()
    bars = load_bars(session)
    log.info("loaded %s bars for %s symbols", len(bars), bars["symbol"].nunique())
    results = {"run_at": pd.Timestamp.now(tz="UTC").isoformat(), "settings": {
        "horizon_sessions": HORIZON, "top_k": TOP_K, "cost_per_side_pct": COST_PER_SIDE,
        "first_test_year": FIRST_TEST_YEAR, "embargo_days": EMBARGO_DAYS, "features": MODEL_FEATURES, "gate": GATE}}

    for label, pit in (("point_in_time", True), ("survivors_only", False)):
        d = build_dataset(bars, point_in_time=pit)
        d = walk_forward(d)
        d["momentum"] = d["r_mom_12_1"]
        d["reversal"] = -d["r_ret_5d"]
        d["random"] = np.random.default_rng(0).random(len(d))
        section = {"rows": len(d), "symbols": int(d["symbol"].nunique()),
                   "test_from": str(d.loc[d["date"].dt.year >= FIRST_TEST_YEAR, "date"].min().date()),
                   "test_to": str(d.loc[d["excess"].notna(), "date"].max().date())}
        weekly = {}
        for score in ("p", "momentum", "reversal", "random"):
            weekly[score] = weekly_portfolios(d, score)
            section["model" if score == "p" else score] = summarize(weekly[score])
        section["calibration"] = calibration(d)
        section["confidence_gate"] = confidence_gate(weekly["p"])
        best = max(section[b]["top_weekly_excess_net_pct"] for b in ("momentum", "reversal", "random"))
        section["gate"] = gate(section["model"], best)
        results[label] = section
        log.info("%s done (%.0fs)", label, time.time() - t0)
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 1 ranking study (research only)")
    parser.add_argument("cmd", choices=["fetch", "run"])
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    with Session(get_engine()) as session:
        if args.cmd == "fetch":
            print(fetch_former_members(session))
            return 0
        results = run(session)
    out = CACHE.parent / "rank_results.json"
    out.write_text(json.dumps(results, indent=2, default=str))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
