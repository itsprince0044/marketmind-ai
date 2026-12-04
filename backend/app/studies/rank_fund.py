"""Phase 2: do company fundamentals (SEC filings) add what price data couldn't?

    python -m app.studies.rank_fund fetch   # SEC companyfacts + Yahoo splits into research_cache/ (needs SEC_USER_AGENT)
    python -m app.studies.rank_fund run     # writes research_cache/rank_fund_results.json

Same honest setup as Phases 1/1b: point-in-time index membership, walk-forward by year, trading costs,
one decision per holding period. Fundamentals enter only from the day after the SEC received them.

Variants (fixed before the run), each scored by the price+fundamentals model ("p") and compared with,
built exactly the same way: the Phase 1 price-only model, value, quality, earnings surprise (SUE),
momentum, reversal and random. Pass rules: Phase 1b's (t >= 2.5, or <= -2.5 for avoid lists), and the
model must beat every one of those alternatives, including the price-only model.
"""

import argparse
import json
import logging
import sys
import time

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine
from app.studies import fundamentals as fu
from app.studies.rank import MODEL_FEATURES, build_dataset, walk_forward
from app.studies.rank_1b import check, portfolio, summarize
from app.studies.universe import CACHE, load_bars

log = logging.getLogger(__name__)

WEEK, MONTH = 5, 21
FUND_RANKS = [f"r_{c}" for c in fu.FEATURES]
VARIANTS = {  # name: (horizon, size, keep_within, side)
    "W-hold30": (WEEK, 10, 30, "top"),
    "W-avoid10": (WEEK, 10, None, "bottom"),
    "M-top10": (MONTH, 10, None, "top"),
    "M-decile": (MONTH, 0.10, None, "top"),
    "M-avoid10": (MONTH, 10, None, "bottom"),
}
ALTERNATIVES = ("price_model", "value", "quality", "sue", "momentum", "reversal", "random")


def add_fundamentals(d: pd.DataFrame, bars: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Merge daily fundamental features per symbol, then rank them against the same day's index members."""
    frames, covered = [], 0
    for symbol, g in bars.groupby("symbol", sort=False):
        facts, splits = fu.load(symbol)
        if facts is None:
            continue
        prices = g.assign(date=pd.to_datetime(g["date"]))
        frames.append(fu.daily_features(prices, facts, splits).assign(symbol=symbol))
        covered += 1
    f = pd.concat(frames, ignore_index=True)
    d = d.merge(f, on=["symbol", "date"], how="left")
    d[FUND_RANKS] = d.groupby("date")[fu.FEATURES].rank(pct=True).to_numpy(dtype="float32")
    has = d["r_ey"].notna() | d["r_roa"].notna()
    return d, {"symbols_with_fundamentals": covered,
               "share_of_rows_with_fundamentals": round(float(has.mean()), 3)}


def scores(d: pd.DataFrame) -> pd.DataFrame:
    """Single-idea baselines, each a cross-sectional rank (higher = better outlook)."""
    mean = lambda cols: d[cols].mean(axis=1, skipna=True)  # noqa: E731
    d["value"] = mean(["r_ey", "r_bm", "r_sy", "r_cfy"])
    d["quality"] = mean(["r_gpa", "r_roa"]) - d["r_accruals"].fillna(0.5) + 0.5  # profitable, cash-backed earnings
    d["sue"] = d["r_sue"]
    d["momentum"], d["reversal"] = d["r_mom_12_1"], -d["r_ret_5d"]
    d["random"] = np.random.default_rng(0).random(len(d))
    return d


def run(session: Session) -> dict:
    t0 = time.time()
    bars = load_bars(session)
    results = {"run_at": pd.Timestamp.now(tz="UTC").isoformat(), "features": MODEL_FEATURES + FUND_RANKS,
               "variants": {}}
    for horizon in (WEEK, MONTH):
        d, coverage = add_fundamentals(build_dataset(bars, horizon=horizon), bars)
        results.setdefault("coverage", coverage)
        d = walk_forward(d, horizon=horizon, features=MODEL_FEATURES, out="price_model")
        d = walk_forward(d, horizon=horizon, features=MODEL_FEATURES + FUND_RANKS, out="p")
        d = scores(d)
        for name, (h, size, keep, side) in VARIANTS.items():
            if h != horizon:
                continue
            res = {s: summarize(portfolio(d, s, h, size, keep, side), h) for s in ("p", *ALTERNATIVES)}
            res["gate"] = check(side, res["p"], {s: res[s] for s in ALTERNATIVES})
            results["variants"][name] = res
            log.info("%s: net %.3f%% t %.2f passed=%s", name, res["p"]["excess_net_pct"], res["p"]["t_stat"],
                     res["gate"]["passed"])
        del d
        log.info("horizon %s done (%.0fs)", horizon, time.time() - t0)
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 2 fundamentals study (research only)")
    parser.add_argument("cmd", choices=["fetch", "run"])
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.cmd == "fetch":
        print(fu.fetch_all(get_settings().sec_user_agent))
        return 0
    with Session(get_engine()) as session:
        results = run(session)
    out = CACHE.parent / "rank_fund_results.json"
    out.write_text(json.dumps(results, indent=2, default=str))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
