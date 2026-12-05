"""Silent forward test of the weekly "weakest outlook" list (Phase 2's price + fundamentals model).

    python -m app.studies.forward run      # hourly-safe: picks if a week just ended, scores what's due
    python -m app.studies.forward status   # results so far, and the pass rule

Why: in backtests this list lagged SPY by ~8-9% a year but never cleared the strict bar, and every extra
backtest variant raises the odds of a lucky pass. Weeks that haven't happened yet can't be overfitted.

How: after the last session of each week closes (and the app's nightly job has stored that day's
prices), train the model on everything known up to 2 weeks earlier, score every stock in the index,
store the 10 weakest with their closing prices. Five sessions later, compare each with SPY.
Nothing here is shown to users. Weeks the computer slept through are skipped, never back-filled:
a pick must be stored before the next session opens.

Pass rule, fixed before the first pick (one pre-registered test, so t <= -2.0 is the bar):
after at least 52 scored weeks, the weekly average excess return is below zero with t <= -2.0.
"""

import argparse
import logging
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine, init_db
from app.models import ForwardPick, Instrument, PriceBar
from app.studies import fundamentals as fu
from app.studies.rank import EMBARGO_DAYS, MODEL_FEATURES, build_dataset, make_model, tstat
from app.studies.rank_fund import FUND_RANKS, add_fundamentals
from app.studies.universe import load_bars
from app.services.validation import get_calendar, last_completed_session

log = logging.getLogger(__name__)

MODEL_VERSION = "avoid10-weekly-pf-v1"
HORIZON, TOP_K = 5, 10
SETTLE = timedelta(hours=1)
GATE = {"min_weeks": 52, "mean_excess_lt": 0.0, "t_stat_le": -2.0}
FEATURES = MODEL_FEATURES + FUND_RANKS


def week_end(session: Session, now: datetime, strict: bool = True) -> tuple[object, str | None]:
    """(as_of, None) once the week's last session has closed and its prices are stored, else (None, why not).
    strict: only until the next session opens (the forward test never back-fills); otherwise the latest week end."""
    cal = get_calendar("XNYS")
    as_of = last_completed_session("XNYS", now)
    if as_of is None:
        return None, "no completed session"
    nxt = cal.next_session(pd.Timestamp(as_of))
    if nxt.date().isocalendar()[:2] == as_of.isocalendar()[:2]:
        if strict:
            return None, f"{as_of} is not the last session of its week"
        while nxt.date().isocalendar()[:2] == as_of.isocalendar()[:2]:  # step back to the previous week's end
            nxt = pd.Timestamp(as_of)
            as_of = cal.previous_session(nxt).date()
    if now < cal.session_close(pd.Timestamp(as_of)) + SETTLE:
        return None, f"{as_of} closed less than {SETTLE} ago"
    if strict and now >= cal.session_open(nxt):
        return None, f"too late for {as_of}: the next session has opened (week skipped, never back-filled)"
    if not _close(session, "SPY", as_of):
        return None, f"prices for {as_of} not stored yet (the nightly job ingests them first)"
    return as_of, None


def due(session: Session, now: datetime) -> tuple[object, str | None]:
    """(as_of, None) when a week just ended and its list isn't stored yet, else (None, why not)."""
    as_of, why = week_end(session, now)
    if as_of and session.scalar(select(ForwardPick.id).where(ForwardPick.model_version == MODEL_VERSION,
                                                             ForwardPick.as_of == as_of).limit(1)):
        return None, f"list for {as_of} already stored"
    return as_of, why


def _close(session: Session, symbol: str, day) -> float | None:
    return session.scalar(select(PriceBar.close).join(Instrument).where(
        Instrument.market == "US", Instrument.symbol == symbol, PriceBar.session_date == day))


def make_list(session: Session, as_of) -> list[ForwardPick]:
    fu.fetch_all(get_settings().sec_user_agent, refresh_days=6)  # this week's new filings and splits
    bars = load_bars(session)
    bars = bars[bars["date"] <= as_of]  # nothing after the decision point, whatever the cache holds
    d, _ = add_fundamentals(build_dataset(bars, horizon=HORIZON), bars)
    cutoff = pd.Timestamp(as_of) - pd.Timedelta(days=EMBARGO_DAYS)
    train = d[(d["date"] < cutoff) & d["excess"].notna()]
    train = train[train["date"].isin(np.sort(train["date"].unique())[::HORIZON])]
    model = make_model().fit(train[FEATURES], (train["excess"] > 0).astype(int))
    today = d[d["date"] == pd.Timestamp(as_of)].copy()
    if len(today) < 300:  # the index has ~500 members; far fewer means missing prices, not a real list
        raise RuntimeError(f"only {len(today)} index members have data for {as_of}; not storing a list")
    today["p"] = model.predict_proba(today[FEATURES])[:, 1]
    spy = _close(session, "SPY", as_of)
    picks = [ForwardPick(model_version=MODEL_VERSION, as_of=as_of, symbol=r.symbol, rank=i + 1, p=round(float(r.p), 5),
                         entry_close=float(r.close), spy_entry_close=spy)
             for i, r in enumerate(today.nsmallest(TOP_K, "p").itertuples())]
    session.add_all(picks)
    session.commit()
    return picks


def score_due(session: Session, now: datetime) -> int:
    """Fill in the outcome of every pick whose week has finished and whose prices are stored."""
    cal = get_calendar("XNYS")
    open_picks = session.scalars(select(ForwardPick).where(ForwardPick.excess_pct.is_(None))).all()
    done = 0
    for p in open_picks:
        exit_day = cal.sessions_in_range(pd.Timestamp(p.as_of), pd.Timestamp(p.as_of) + pd.Timedelta(days=20))
        if len(exit_day) <= HORIZON:
            continue
        exit_day = exit_day[HORIZON].date()
        stock, spy = _close(session, p.symbol, exit_day), _close(session, "SPY", exit_day)
        if stock is None or spy is None:
            continue  # not ingested yet (or the stock stopped trading: stays open and is reported by status)
        p.exit_date, p.exit_close, p.spy_exit_close = exit_day, stock, spy
        p.excess_pct = round((stock / p.entry_close - spy / p.spy_entry_close) * 100, 4)
        p.scored_at = now
        done += 1
    session.commit()
    return done


def status(session: Session) -> dict:
    rows = session.execute(select(ForwardPick.as_of, ForwardPick.excess_pct).where(
        ForwardPick.model_version == MODEL_VERSION)).all()
    df = pd.DataFrame(rows, columns=["as_of", "excess"])
    if df.empty:
        return {"model": MODEL_VERSION, "weeks_listed": 0, "gate": GATE, "verdict": "no lists yet"}
    weekly = df.groupby("as_of")["excess"].agg(["mean", "size", "count"])  # size = picks, count = scored
    weekly.columns = ["mean", "picks", "scored"]
    full = weekly[weekly["scored"] == weekly["picks"]]["mean"]
    t = tstat(full)
    verdict = ("waiting: needs at least %d scored weeks" % GATE["min_weeks"] if len(full) < GATE["min_weeks"] else
               "PASSED" if full.mean() < GATE["mean_excess_lt"] and t <= GATE["t_stat_le"] else "FAILED")
    return {"model": MODEL_VERSION, "weeks_listed": len(weekly), "weeks_scored": len(full),
            "mean_weekly_excess_pct": round(float(full.mean()), 4) if len(full) else None,
            "t_stat": round(t, 2), "picks_lagging_spy": round(float((df["excess"].dropna() < 0).mean()), 4)
            if df["excess"].notna().any() else None,
            "open_picks": int(df["excess"].isna().sum()), "gate": GATE, "verdict": verdict}


def run(session: Session, now: datetime) -> str:
    scored = score_due(session, now)
    as_of, why = due(session, now)
    if as_of is None:
        return f"scored {scored}; no new list ({why})"
    picks = make_list(session, as_of)
    return f"scored {scored}; stored {len(picks)} picks for {as_of}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Silent forward test of the weekly avoid list")
    parser.add_argument("cmd", choices=["run", "status"])
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s forward: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    init_db()
    with Session(get_engine()) as session:
        if args.cmd == "status":
            for k, v in status(session).items():
                print(f"{k}: {v}")
            return 0
        try:
            log.info(run(session, datetime.now(timezone.utc)))
        except Exception as exc:  # the hourly job must keep going; the error is logged and retried next hour
            session.rollback()
            log.error("failed: %s: %s", type(exc).__name__, exc)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
