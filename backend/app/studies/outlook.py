"""Weekly model outlook for the dashboard: three signals combined, with their honest 5-year record.

    python -m app.studies.outlook run                    # hourly-safe: builds the list once per week end
    python -m app.studies.outlook build [--as-of DATE]   # build now (default: the last completed session)

What it does, fixed before any result was seen:
  - Three signals score every S&P 500 member on the as-of date:
      1. the price + fundamentals model (LightGBM: 18 price features + SEC filings), trained on data that
         ends two weeks earlier,
      2. 12-month momentum (skipping the last month),
      3. 1-week reversal (last week's losers tend to bounce).
    The outlook score is the average of the three ranks.
  - Leans up: the top 10. Leans down: the bottom 10. Window: the next 5 trading days, close to close.
  - Watch: index members with an earnings report inside the window (no prediction: earnings move prices
    both ways).
  - Track record: the same lists rebuilt every week of the last 5 years, walk-forward (each year's model
    trained only on earlier years), vs SPY. Leans-up results are after 0.10% trading costs per side.
The record, good or bad, is stored with the list and shown next to it. Nothing here is investment advice.
"""

import argparse
import logging
import sys
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine, init_db
from app.models import CorporateEvent, Instrument, Outlook
from app.services.validation import get_calendar, last_completed_session
from app.studies import fundamentals as fu
from app.studies.forward import _close, week_end
from app.studies.rank import EMBARGO_DAYS, MODEL_FEATURES, build_dataset, make_model
from app.studies.rank_1b import portfolio, summarize
from app.studies.rank_fund import FUND_RANKS, add_fundamentals
from app.studies.universe import load_bars

log = logging.getLogger(__name__)

MODEL_VERSION = "outlook-3signal-v1"
HORIZON, K, TRACK_YEARS = 5, 10, 5
FEATURES = MODEL_FEATURES + FUND_RANKS
SIGNALS = {"model": "AI model (prices + SEC filings)", "momentum": "12-month momentum",
           "reversal": "1-week reversal"}


def _fit(d: pd.DataFrame, cutoff: pd.Timestamp):
    train = d[(d["date"] < cutoff) & d["excess"].notna()]
    train = train[train["date"].isin(np.sort(train["date"].unique())[::HORIZON])]  # one row per target window
    return make_model().fit(train[FEATURES], (train["excess"] > 0).astype(int))


def score(d: pd.DataFrame, as_of: pd.Timestamp) -> pd.DataFrame:
    """Adds model / momentum / reversal ranks and the combined score, walk-forward over the track window."""
    start = as_of - pd.DateOffset(years=TRACK_YEARS)
    d["p"] = np.nan
    for year in range(start.year, as_of.year + 1):
        cutoff = pd.Timestamp(year, 1, 1) - pd.Timedelta(days=EMBARGO_DAYS)
        rows = (d["date"].dt.year == year) & (d["date"] >= start) & (d["date"] < as_of)
        if rows.any():
            d.loc[rows, "p"] = _fit(d, cutoff).predict_proba(d.loc[rows, FEATURES])[:, 1]
            log.info("track year %s scored", year)
    today = d["date"] == as_of
    d.loc[today, "p"] = _fit(d, as_of - pd.Timedelta(days=EMBARGO_DAYS)).predict_proba(d.loc[today, FEATURES])[:, 1]
    d = d[d["date"] >= start].copy()
    d["model"] = d.groupby("date")["p"].rank(pct=True)
    d["momentum"], d["reversal"] = d["r_mom_12_1"], 1 - d["r_ret_5d"]
    d["score"] = d[list(SIGNALS)].mean(axis=1, skipna=True)
    return d


def track_record(d: pd.DataFrame, as_of: pd.Timestamp) -> dict:
    past = d[d["date"] < as_of]
    out = {}
    for side, key in (("top", "up"), ("bottom", "down")):
        res = {s: summarize(portfolio(past, s, HORIZON, K, None, side), HORIZON) for s in ("score", *SIGNALS)}
        out[key] = {s: {k: r[k] for k in ("periods", "excess_net_pct", "net_annualized_pct", "t_stat",
                                           "pick_hit_rate", "periods_positive", "net_by_year_pct")}
                    for s, r in res.items()}
    out["from"] = str(past["date"].min().date())
    out["to"] = str(past["date"].max().date())
    return out


def _row(r, side: str) -> dict:
    agree = [s for s in SIGNALS if (r[s] >= 0.7 if side == "up" else r[s] <= 0.3)]
    return {"symbol": r["symbol"], "close": round(float(r["close"]), 2), "score": round(float(r["score"]), 3),
            "ranks": {s: round(float(r[s]), 3) for s in SIGNALS},
            "signals_agreeing": agree, "week_change_pct": round(float(r["ret_5d"]), 2)}


def build(session: Session, as_of: date) -> dict:
    fu.fetch_all(get_settings().sec_user_agent, refresh_days=6)
    bars = load_bars(session)
    bars = bars[bars["date"] <= as_of]  # nothing after the decision point
    d, coverage = add_fundamentals(build_dataset(bars, horizon=HORIZON), bars)
    t = pd.Timestamp(as_of)
    d = score(d, t)
    today = d[d["date"] == t]
    if len(today) < 300:  # the index has ~500 members; far fewer means missing prices, not a real list
        raise RuntimeError(f"only {len(today)} index members have data for {as_of}; not storing an outlook")

    cal = get_calendar("XNYS")
    window = cal.sessions_in_range(t, t + pd.Timedelta(days=20))[: HORIZON + 1]
    ends = window[-1].date()
    up = [_row(r, "up") for _, r in today.nlargest(K, "score").iterrows()]
    down = [_row(r, "down") for _, r in today.nsmallest(K, "score").iterrows()]
    members = set(today["symbol"])
    events = session.execute(select(Instrument.symbol, CorporateEvent.event_date, CorporateEvent.details)
                             .join(Instrument).where(Instrument.market == "US", CorporateEvent.kind == "earnings",
                                                     CorporateEvent.event_date > as_of,
                                                     CorporateEvent.event_date <= ends)
                             .order_by(CorporateEvent.event_date)).all()
    listed = {r["symbol"]: k for k, rows in (("up", up), ("down", down)) for r in rows}
    watch = [{"symbol": s, "earnings_date": str(day), "timing": (det or {}).get("timing"), "on_list": listed.get(s)}
             for s, day, det in events if s in members]
    return {
        "model_version": MODEL_VERSION, "as_of": str(as_of), "window_start": str(as_of), "window_end": str(ends),
        "horizon_sessions": HORIZON, "made_at": datetime.now(timezone.utc).isoformat(),
        "stocks_scored": int(len(today)), "signals": SIGNALS,
        "spy_close": _close(session, "SPY", as_of),
        "up": up, "down": down, "watch": watch[:12], "watch_total": len(watch),
        "track_record": track_record(d, t), "coverage": coverage,
        "method": "Average rank of three signals across every S&P 500 member that day. Lists are rebuilt "
                  "once a week, after the week's last close.",
        "disclaimer": "A statistical outlook, not investment advice. It is often wrong; see its track record.",
    }


def save(session: Session, payload: dict) -> Outlook:
    as_of = date.fromisoformat(payload["as_of"])
    row = session.scalar(select(Outlook).where(Outlook.as_of == as_of)) or Outlook(as_of=as_of)
    row.model_version, row.payload = MODEL_VERSION, payload
    session.add(row)
    session.commit()
    return row


def due(session: Session, now: datetime) -> tuple[date | None, str | None]:
    as_of, why = week_end(session, now, strict=False)
    if as_of and session.scalar(select(Outlook.id).where(Outlook.as_of == as_of)):
        return None, f"outlook for {as_of} already stored"
    return as_of, why


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Weekly model outlook for the dashboard")
    parser.add_argument("cmd", choices=["run", "build"])
    parser.add_argument("--as-of", type=date.fromisoformat)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s outlook: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    init_db()
    now = datetime.now(timezone.utc)
    with Session(get_engine()) as session:
        try:
            if args.cmd == "run":
                as_of, why = due(session, now)
                if as_of is None:
                    log.info("no new outlook (%s)", why)
                    return 0
            else:
                as_of = args.as_of or last_completed_session("XNYS", now)
            p = save(session, build(session, as_of)).payload
            log.info("stored outlook for %s: up %s | down %s", as_of, [r["symbol"] for r in p["up"]],
                     [r["symbol"] for r in p["down"]])
        except Exception as exc:  # the hourly job must keep going; logged and retried next hour
            session.rollback()
            log.error("failed: %s: %s", type(exc).__name__, exc)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
