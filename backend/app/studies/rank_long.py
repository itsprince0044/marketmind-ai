"""Phase 3: longer horizons (3, 6, 12 months) and mid-size companies (S&P 400). Research only.

    python -m app.studies.rank_long fetch   # once: S&P 400 prices (research_cache/prices_mid) and SEC filings
    python -m app.studies.rank_long run [--only large|mid]   # writes research_cache/rank_long_results.json

Why: Phases 1-2 found no buy signal over a week or a month in S&P 500 stocks. Research on value, momentum,
quality and earnings surprise says these effects are stronger over months and in less-watched companies.

Fixed before the first run:
- Universes: point-in-time S&P 500 ("large") and S&P 400 ("mid", membership from Wikipedia's change log,
  complete from 2012). Test years 2012 onward, each scored by a model trained only on earlier years.
- A new group every month (21 sessions), held 63, 126 or 252 sessions, so groups overlap; t-stats use
  Newey-West errors to account for that.
- Benchmark: the equal-weighted average member of the same index on the same day, so a list only scores
  by picking better companies, not by being smaller or larger than SPY.
- Lists: top 10% (buy) and bottom 10% (avoid) of each score. Costs per side: 0.10% large, 0.25% mid,
  charged on every group as if fully traded.
- Pass rule for any list: right direction, t >= 3.0 (about 100 lists are tested, so 2.0 would pass
  several by luck) and the right direction in at least 60% of years. Model lists must also beat the best
  single-idea score.
"""

import argparse
import json
import logging
import sys
import time
from datetime import date

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine, init_db
from app.models import Instrument
from app.studies import fundamentals as fu
from app.studies.rank import FIRST_TEST_YEAR, MODEL_FEATURES, build_dataset, walk_forward
from app.studies.rank_fund import FUND_RANKS, add_fundamentals, scores
from app.studies.universe import CACHE, MEMBERSHIP, ROOT, fetch_former_members, load_bars, membership

log = logging.getLogger(__name__)

MID_MEMBERSHIP = ROOT / "universe" / "sp400_membership.csv"
MID_CACHE = ROOT / "research_cache" / "prices_mid"
RESULTS = ROOT / "research_cache" / "rank_long_results.json"
UNIVERSES = {"large": MEMBERSHIP, "mid": MID_MEMBERSHIP}
HORIZONS = {"3m": 63, "6m": 126, "12m": 252}
STEP, DECILE = 21, 0.10
COST = {"large": 0.10, "mid": 0.25}
SCORES = ("p", "momentum", "value", "quality", "sue", "lowvol", "trend", "random")
GATE = {"t_ge": 3.0, "share_of_years_right_ge": 0.6}


def nw_t(x: pd.Series, lags: int) -> float:
    """t-stat of the mean with Newey-West errors: overlapping holding periods make plain t-stats too big."""
    x = np.asarray(x.dropna(), dtype=float)
    n = len(x)
    if n < 5:
        return 0.0
    e = x - x.mean()
    v = e @ e / n
    for lag in range(1, min(lags, n - 1) + 1):
        v += 2 * (1 - lag / (lags + 1)) * (e[lag:] @ e[:-lag]) / n
    return float(x.mean() / np.sqrt(v / n)) if v > 0 else 0.0


def groups(d: pd.DataFrame, score: str, cost: float) -> pd.DataFrame:
    """One row per monthly group: top and bottom decile excess over the average member, after costs for top."""
    test = d[(d["date"].dt.year >= FIRST_TEST_YEAR) & d["excess"].notna() & d[score].notna()]
    starts = set(np.sort(test["date"].unique())[::STEP])
    rows = []
    for t, g in test[test["date"].isin(starts)].groupby("date"):
        n = max(1, round(len(g) * DECILE))
        g = g.sort_values(score)
        top, bottom = g.tail(n)["excess"], g.head(n)["excess"]
        rows.append({"date": t, "members": len(g), "top": top.mean() - 2 * cost, "bottom": bottom.mean(),
                     "top_hit": (top > 0).mean(), "spread": top.mean() - bottom.mean()})
    return pd.DataFrame(rows)


def summarize(w: pd.DataFrame, h: int) -> dict:
    lags, per_year = h // STEP - 1, 252 / h
    years = w.groupby(w["date"].dt.year)[["top", "bottom"]].mean()
    return {
        "groups": len(w), "avg_members": round(w["members"].mean(), 1),
        "top_per_year_pct": round(w["top"].mean() * per_year, 2), "top_t": round(nw_t(w["top"], lags), 2),
        "top_years_positive": round(float((years["top"] > 0).mean()), 3),
        "top_hit_rate": round(w["top_hit"].mean(), 4),
        "bottom_per_year_pct": round(w["bottom"].mean() * per_year, 2), "bottom_t": round(nw_t(w["bottom"], lags), 2),
        "bottom_years_negative": round(float((years["bottom"] < 0).mean()), 3),
        "spread_per_year_pct": round(w["spread"].mean() * per_year, 2), "spread_t": round(nw_t(w["spread"], lags), 2),
        "top_by_year_pct": {int(y): round(v * per_year, 2) for y, v in years["top"].items()},
    }


def verdicts(res: dict) -> dict:
    """Which lists pass the fixed rule. Model lists must also beat every single-idea score."""
    out = {}
    singles = [s for s in SCORES if s not in ("p", "random")]
    for s, r in res.items():
        buy = r["top_per_year_pct"] > 0 and r["top_t"] >= GATE["t_ge"] and r["top_years_positive"] >= GATE["share_of_years_right_ge"]
        avoid = (r["bottom_per_year_pct"] < 0 and r["bottom_t"] <= -GATE["t_ge"]
                 and r["bottom_years_negative"] >= GATE["share_of_years_right_ge"])
        if s == "p":
            buy = buy and r["top_per_year_pct"] > max(res[x]["top_per_year_pct"] for x in singles)
            avoid = avoid and r["bottom_per_year_pct"] < min(res[x]["bottom_per_year_pct"] for x in singles)
        out[s] = {"buy": bool(buy), "avoid": bool(avoid)}
    return out


def study(bars: pd.DataFrame, members: pd.DataFrame, h: int, cost: float) -> dict:
    d = build_dataset(bars, horizon=h, members=members)
    d["excess"] = d["fwd"] - d.groupby("date")["fwd"].transform("mean")  # vs the average member that day
    d, coverage = add_fundamentals(d, bars)
    d = walk_forward(d, horizon=h, features=MODEL_FEATURES + FUND_RANKS, step=STEP)
    d = scores(d)
    d["lowvol"] = 1 - d["r_volatility_20d"]
    d["trend"] = d[["r_dist_sma_50", "r_dist_sma_200"]].mean(axis=1)
    res = {s: summarize(groups(d, s, cost), h) for s in SCORES}
    return {"coverage": coverage, "results": res, "passed": verdicts(res)}


def priced_mid(session: Session, m: pd.DataFrame) -> set[str]:
    db = set(session.scalars(select(Instrument.symbol).where(Instrument.market == "US")))
    files = {p.stem for c in (CACHE, MID_CACHE) for p in c.glob("*.csv")}
    return (db | files) & set(m["ticker"])


def fetch(session: Session) -> dict:
    m = membership(MID_MEMBERSHIP)
    prices = fetch_former_members(session, since=date(FIRST_TEST_YEAR, 1, 1), m=m, cache=MID_CACHE)
    log.info("prices: %s", prices)
    sec = fu.fetch_all(get_settings().sec_user_agent, m=m, tickers=priced_mid(session, m))
    return {"prices": prices, "sec": sec}


def run(session: Session, only: str | None = None) -> dict:
    t0 = time.time()
    bars = load_bars(session, (CACHE,) if only == "large" else (CACHE, MID_CACHE))
    out = {"run_at": pd.Timestamp.now(tz="UTC").isoformat(),
           "settings": {"horizons": HORIZONS, "step": STEP, "decile": DECILE, "cost_per_side_pct": COST,
                        "gate": GATE, "benchmark": "equal-weighted average index member"}, "universes": {}}
    prev = json.loads(RESULTS.read_text())["universes"] if only and RESULTS.exists() else {}
    out["universes"] = {u: r for u, r in prev.items() if u != only}  # keep the other universe's last results
    for u, path in UNIVERSES.items():
        if only and u != only:
            continue
        members = membership(path)
        for name, h in HORIZONS.items():
            r = study(bars, members, h, COST[u])
            out["universes"].setdefault(u, {})[name] = r
            p = r["results"]["p"]
            log.info("%s %s: model top %+.1f%%/yr t %.2f; momentum %+.1f%% t %.2f (%.0fs)", u, name,
                     p["top_per_year_pct"], p["top_t"], r["results"]["momentum"]["top_per_year_pct"],
                     r["results"]["momentum"]["top_t"], time.time() - t0)
            RESULTS.write_text(json.dumps(out, indent=1))  # partial results survive a crash
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 3: long horizons and mid caps (research only)")
    parser.add_argument("cmd", choices=["fetch", "run"])
    parser.add_argument("--only", choices=list(UNIVERSES))
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    init_db()
    with Session(get_engine()) as session:
        print(json.dumps(fetch(session) if args.cmd == "fetch" else run(session, args.only), indent=1)[:4000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
