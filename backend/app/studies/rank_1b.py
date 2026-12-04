"""Phase 1b: same honest setup as Phase 1 (app.studies.rank), testing what Phase 1 suggested.

    python -m app.studies.rank_1b        # writes research_cache/rank_1b_results.json

Variants, all fixed before the run:
  buy side   W-hold30   weekly model, 10 stocks, keep a holding while it stays in the top 30 (less trading)
             W-decile   weekly model, the top 10% (~50 stocks), equal weight
             M-top10    monthly model (21-session target), 10 stocks, rebalanced monthly
             M-decile   monthly model, top 10%, rebalanced monthly
  avoid side W-avoid10  weekly model's bottom 10 ("weakest outlook")
             M-avoid10  monthly model's bottom 10
Each is compared with momentum, reversal and random scores built the SAME way (same size, same
rebalancing, same holding rule). Plus: does isotonic calibration make the probabilities honest?

Several variants are tested at once, so one could pass by luck: the bar is raised to t >= 2.5.
"""

import json
import logging
import sys
import time

import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from sqlalchemy.orm import Session

from app.db import get_engine
from app.studies.rank import COST_PER_SIDE, FIRST_TEST_YEAR, build_dataset, tstat, walk_forward
from app.studies.universe import CACHE, load_bars

log = logging.getLogger(__name__)

WEEK, MONTH = 5, 21
SCORES = ("p", "momentum", "reversal", "random")
VARIANTS = {  # name: (horizon, size, keep_within, side)
    "W-hold30": (WEEK, 10, 30, "top"),
    "W-decile": (WEEK, 0.10, None, "top"),
    "M-top10": (MONTH, 10, None, "top"),
    "M-decile": (MONTH, 0.10, None, "top"),
    "W-avoid10": (WEEK, 10, None, "bottom"),
    "M-avoid10": (MONTH, 10, None, "bottom"),
}
BUY_GATE = {"net_excess_gt": 0.0, "t_stat_ge": 2.5, "share_of_years_positive_ge": 0.6, "pick_hit_rate_ge": 0.52,
            "beats_best_baseline": True}
AVOID_GATE = {"excess_lt": 0.0, "t_stat_le": -2.5, "share_of_years_negative_ge": 0.6, "pick_miss_rate_ge": 0.52,
              "beats_best_baseline": True}  # an avoid list is a warning, not a trade: no costs charged


def portfolio(d: pd.DataFrame, score: str, step: int, size: int | float, keep_within: int | None = None,
              side: str = "top") -> pd.DataFrame:
    """Equal-weight picks every `step` sessions. size: a count, or a fraction of the day's universe.
    keep_within: keep a current holding while it ranks inside this many (cuts trading); side: top or bottom."""
    test = d[(d["date"].dt.year >= FIRST_TEST_YEAR) & d["excess"].notna() & d[score].notna()]
    rebalance = set(np.sort(test["date"].unique())[::step])
    rows, held = [], set()
    for t, g in test[test["date"].isin(rebalance)].groupby("date"):
        g = g.sort_values(score, ascending=(side == "bottom"))  # best first for top, worst first for bottom
        n = size if isinstance(size, int) else max(1, round(len(g) * size))
        order = list(g["symbol"])
        if keep_within:
            zone = set(order[:keep_within])
            keep = [s for s in order if s in held and s in zone][:n]
            picks = keep + [s for s in order if s not in keep][: n - len(keep)]
        else:
            picks = order[:n]
        new = set(picks) - held
        turnover = len(new) / n
        held = set(picks)
        chosen = g[g["symbol"].isin(held)]
        gross = chosen["excess"].mean()
        rows.append({"date": t, "n": n, "excess": gross,
                     "net": gross - (turnover * 2 * COST_PER_SIDE if side == "top" else 0.0),
                     "hit": (chosen["excess"] > 0).mean(), "turnover": turnover,
                     "avg_p": chosen["p"].mean() if "p" in chosen else np.nan})
    return pd.DataFrame(rows)


def summarize(w: pd.DataFrame, step: int) -> dict:
    by_year = w.groupby(w["date"].dt.year)["net"].mean()
    per_year = 252 / step
    return {
        "periods": len(w), "picks_per_period": round(w["n"].mean(), 1),
        "excess_gross_pct": round(w["excess"].mean(), 4), "excess_net_pct": round(w["net"].mean(), 4),
        "net_annualized_pct": round(w["net"].mean() * per_year, 2), "t_stat": round(tstat(w["net"]), 2),
        "pick_hit_rate": round(w["hit"].mean(), 4), "pick_miss_rate": round(1 - w["hit"].mean(), 4),
        "periods_positive": round((w["net"] > 0).mean(), 4), "avg_turnover": round(w["turnover"].mean(), 3),
        "share_of_years_positive": round((by_year > 0).mean(), 3),
        "share_of_years_negative": round((by_year < 0).mean(), 3),
        "net_by_year_pct": {int(y): round(v, 3) for y, v in by_year.items()},
    }


def check(side: str, m: dict, baselines: dict[str, dict]) -> dict:
    if side == "top":
        best = max(b["excess_net_pct"] for b in baselines.values())
        checks = {"net_excess_gt": m["excess_net_pct"] > BUY_GATE["net_excess_gt"],
                  "t_stat_ge": m["t_stat"] >= BUY_GATE["t_stat_ge"],
                  "share_of_years_positive_ge": m["share_of_years_positive"] >= BUY_GATE["share_of_years_positive_ge"],
                  "pick_hit_rate_ge": m["pick_hit_rate"] >= BUY_GATE["pick_hit_rate_ge"],
                  "beats_best_baseline": m["excess_net_pct"] > best}
    else:
        best = min(b["excess_net_pct"] for b in baselines.values())  # the baseline whose bottom picks did worst
        checks = {"excess_lt": m["excess_net_pct"] < AVOID_GATE["excess_lt"],
                  "t_stat_le": m["t_stat"] <= AVOID_GATE["t_stat_le"],
                  "share_of_years_negative_ge": m["share_of_years_negative"] >= AVOID_GATE["share_of_years_negative_ge"],
                  "pick_miss_rate_ge": m["pick_miss_rate"] >= AVOID_GATE["pick_miss_rate_ge"],
                  "beats_best_baseline": m["excess_net_pct"] < best}
    return {"checks": checks, "passed": all(checks.values()), "best_baseline_net_pct": round(best, 4)}


def calibrate(d: pd.DataFrame, step: int) -> pd.Series:
    """Walk-forward isotonic calibration: year Y's probabilities are mapped with what years < Y showed."""
    out = pd.Series(np.nan, index=d.index)
    scored = d[d["p"].notna() & d["excess"].notna()]
    for year in range(FIRST_TEST_YEAR + 1, d["date"].dt.year.max() + 1):
        past = scored[scored["date"].dt.year < year]
        past = past[past["date"].isin(np.sort(past["date"].unique())[::step])]
        iso = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(past["p"], past["excess"] > 0)
        this = (d["date"].dt.year == year) & d["p"].notna()
        out[this] = iso.predict(d.loc[this, "p"])
    return out


def reliability(d: pd.DataFrame, col: str) -> dict:
    t = d[d[col].notna() & d["excess"].notna()]
    bins = pd.cut(t[col], [0, 0.4, 0.45, 0.48, 0.5, 0.52, 0.55, 0.6, 1])
    table = [{"p_range": str(b), "rows": int(len(x)), "avg_p": round(x[col].mean(), 4),
              "actual": round((x["excess"] > 0).mean(), 4)} for b, x in t.groupby(bins, observed=True)]
    ece = sum(r["rows"] * abs(r["avg_p"] - r["actual"]) for r in table) / max(1, sum(r["rows"] for r in table))
    return {"table": table, "expected_calibration_error": round(ece, 4), "max_p": round(float(t[col].max()), 4)}


def run(session: Session) -> dict:
    t0 = time.time()
    bars = load_bars(session)
    results = {"run_at": pd.Timestamp.now(tz="UTC").isoformat(), "cost_per_side_pct": COST_PER_SIDE,
               "buy_gate": BUY_GATE, "avoid_gate": AVOID_GATE, "variants": {}, "calibration": {}}
    for horizon in (WEEK, MONTH):
        d = walk_forward(build_dataset(bars, horizon=horizon), horizon=horizon)
        d["momentum"], d["reversal"] = d["r_mom_12_1"], -d["r_ret_5d"]
        d["random"] = np.random.default_rng(0).random(len(d))
        for name, (h, size, keep, side) in VARIANTS.items():
            if h != horizon:
                continue
            res = {s: summarize(portfolio(d, s, h, size, keep, side), h) for s in SCORES}
            res["gate"] = check(side, res["p"], {s: res[s] for s in SCORES if s != "p"})
            results["variants"][name] = res
            log.info("%s: net %.3f%% t %.2f passed=%s", name, res["p"]["excess_net_pct"], res["p"]["t_stat"],
                     res["gate"]["passed"])
        d["p_cal"] = calibrate(d, horizon)
        eval_rows = d[d["date"].dt.year >= FIRST_TEST_YEAR + 1]
        results["calibration"]["weekly" if horizon == WEEK else "monthly"] = {
            "raw": reliability(eval_rows, "p"), "calibrated": reliability(eval_rows, "p_cal")}
        del d
        log.info("horizon %s done (%.0fs)", horizon, time.time() - t0)
    return results


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    with Session(get_engine()) as session:
        results = run(session)
    out = CACHE.parent / "rank_1b_results.json"
    out.write_text(json.dumps(results, indent=2, default=str))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
