"""Weekly outlook from a panel of prediction agents, each with its honest 5-year record.

    python -m app.studies.outlook run                    # hourly-safe: builds once per week end
    python -m app.studies.outlook build [--as-of DATE]   # build now (default: the latest week end)

Fixed before any result was seen:
  - 11 stock agents, each a different school of thought, score every S&P 500 member every week
    (a rank from 0 = worst outlook to 1 = best). One of them is the AI model (LightGBM on every
    price and SEC-filing feature, walk-forward: each year scored by a model trained only on earlier years).
  - A judge combines them. Each week it weights every agent by how well its rankings matched the next
    week's actual results over the previous 52 weeks (rank correlation, negatives count as 0), using only
    weeks whose outcome was already known. Agents that stop working lose their say automatically.
  - A market agent reads the whole market (trend, breadth, calm) and says how many of 4 checks are risk-on.
  - Every agent, the judge and the market agent are re-run over every week of the last 5 years and
    compared with SPY. Their records, good or bad, are stored with the lists and shown next to them.
Agents are statistical models, not chatbots: a language model has read about 2021-2026, so its
"5-year record" could not be honest. Nothing here is investment advice.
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
from app.studies.rank import COST_PER_SIDE, EMBARGO_DAYS, MODEL_FEATURES, build_dataset, make_model, tstat
from app.studies.rank_fund import FUND_RANKS, add_fundamentals
from app.studies.universe import load_bars

log = logging.getLogger(__name__)

MODEL_VERSION = "outlook-agents-v1"
HORIZON, K, TRACK_YEARS, JUDGE_WEEKS = 5, 10, 5, 52
FEATURES = MODEL_FEATURES + FUND_RANKS


def _mean(d, cols):
    return d[cols].mean(axis=1, skipna=True)


# key: (name, idea, score function on the dataset: higher = better outlook, before re-ranking per day)
AGENTS = {
    "ai": ("AI model", "Machine learning on 30+ price and company-report features at once",
           lambda d: d["p"]),
    "momentum": ("Momentum", "Stocks that rose most over 12 months (skipping the last) keep going",
                 lambda d: d["r_mom_12_1"]),
    "trend": ("Trend follower", "Price above its 50- and 200-day averages",
              lambda d: _mean(d, ["r_dist_sma_50", "r_dist_sma_200"])),
    "high": ("52-week high", "Stocks near their yearly high tend to break out",
             lambda d: d["r_pct_from_52w_high"]),
    "reversal": ("Reversal", "Last week's losers bounce, winners cool",
                 lambda d: 1 - d["r_ret_5d"]),
    "oversold": ("Oversold (RSI)", "Stocks with a low RSI recover",
                 lambda d: 1 - d["r_rsi_14"]),
    "lowvol": ("Low volatility", "Calm stocks beat jumpy ones over time",
               lambda d: 1 - d["r_volatility_20d"]),
    "volume": ("Volume flow", "Heavy volume on a rising week means buyers are in control",
               lambda d: d["ret_5d"].clip(-30, 30) * d["relative_volume"].clip(0, 10)),
    "value": ("Value", "Cheap stocks vs earnings, book, sales and cash flow (SEC filings)",
              lambda d: _mean(d, ["r_ey", "r_bm", "r_sy", "r_cfy"])),
    "quality": ("Quality", "Profitable companies with cash-backed earnings (SEC filings)",
                lambda d: _mean(d, ["r_gpa", "r_roa"]) - d["r_accruals"].fillna(0.5)),
    "surprise": ("Earnings surprise", "Stocks that beat their usual earnings keep drifting up",
                 lambda d: d["r_sue"]),
}


def _fit(d: pd.DataFrame, cutoff: pd.Timestamp):
    train = d[(d["date"] < cutoff) & d["excess"].notna()]
    train = train[train["date"].isin(np.sort(train["date"].unique())[::HORIZON])]  # one row per target window
    return make_model().fit(train[FEATURES], (train["excess"] > 0).astype(int))


def weekly_dates(d: pd.DataFrame, as_of: pd.Timestamp, start: pd.Timestamp) -> list[pd.Timestamp]:
    """Every 5th session counting back from as_of, so as_of is a decision date and windows don't overlap."""
    days = np.sort(d.loc[(d["date"] >= start) & (d["date"] <= as_of), "date"].unique())
    return [pd.Timestamp(x) for x in days[::-HORIZON][::-1]]


def score_agents(d: pd.DataFrame, as_of: pd.Timestamp) -> tuple[pd.DataFrame, list]:
    """Weekly rows only, with every agent's rank. The AI model is walk-forward; today's fit ends 2 weeks back."""
    first = as_of - pd.DateOffset(years=TRACK_YEARS + 1)  # one extra year so the judge has history on day one
    dates = weekly_dates(d, as_of, first)
    d["p"] = np.nan
    for year in range(first.year, as_of.year + 1):
        rows = d["date"].isin(dates) & (d["date"].dt.year == year) & (d["date"] < as_of)
        if rows.any():
            cutoff = pd.Timestamp(year, 1, 1) - pd.Timedelta(days=EMBARGO_DAYS)
            d.loc[rows, "p"] = _fit(d, cutoff).predict_proba(d.loc[rows, FEATURES])[:, 1]
            log.info("AI agent: %s scored", year)
    today = d["date"] == as_of
    d.loc[today, "p"] = _fit(d, as_of - pd.Timedelta(days=EMBARGO_DAYS)).predict_proba(d.loc[today, FEATURES])[:, 1]
    w = d[d["date"].isin(dates)].copy()
    for key, (_, _, fn) in AGENTS.items():
        w[key] = fn(w)
        w[key] = w.groupby("date")[key].rank(pct=True)
    return w, dates


def judge(w: pd.DataFrame, dates: list) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Adds `score`: each week, agents weighted by their positive average rank correlation over the past 52 weeks."""
    w = w.copy()
    w["ex_rank"] = w.groupby("date")["excess"].rank(pct=True)
    ic = pd.DataFrame({k: w.groupby("date").apply(lambda g, k=k: g[k].corr(g["ex_rank"]), include_groups=False)
                       for k in AGENTS}).reindex(dates)
    # week t's outcome is known at the next decision: shift(1) so a week never uses its own result
    weights = ic.shift(1).rolling(JUDGE_WEEKS, min_periods=26).mean().clip(lower=0)
    total = weights.sum(axis=1)
    weights = weights.div(total.where(total > 0), axis=0).fillna(1 / len(AGENTS))
    wt = weights.reindex(w["date"]).to_numpy()
    votes = w[list(AGENTS)].to_numpy()
    w["score"] = np.nansum(votes * wt, axis=1) / np.nansum(np.where(np.isnan(votes), 0, wt), axis=1)
    return w, pd.DataFrame({"ic": ic.mean(), "ic_t": ic.apply(lambda s: tstat(s.dropna())),
                            "weight": weights.iloc[-1]})


def record(w: pd.DataFrame, col: str, side: str) -> dict:
    """Top (or bottom) 10 by `col` each week, held 5 sessions, vs SPY. Top lists pay 0.10% a side on turnover."""
    rows, held = [], set()
    for t, g in w[w["excess"].notna() & w[col].notna()].groupby("date"):
        pick = g.nlargest(K, col) if side == "up" else g.nsmallest(K, col)
        cost = len(set(pick["symbol"]) - held) / K * 2 * COST_PER_SIDE if side == "up" else 0.0
        held = set(pick["symbol"])
        rows.append((t, pick["excess"].mean() - cost, (pick["excess"] > 0).mean()))
    r = pd.DataFrame(rows, columns=["date", "net", "hit"])
    right = r["net"] > 0 if side == "up" else r["net"] < 0
    return {"weeks": len(r), "per_year_pct": round(float(r["net"].mean() * 52), 2), "t_stat": round(tstat(r["net"]), 2),
            "weeks_right": round(float(right.mean()), 3), "picks_beat_spy": round(float(r["hit"].mean()), 3),
            "by_year_pct": {int(y): round(float(v * 52), 1) for y, v in r.groupby(r["date"].dt.year)["net"].mean().items()}}


def market_agent(bars: pd.DataFrame, w: pd.DataFrame, dates: list, start: pd.Timestamp) -> dict:
    """Four risk-on checks on the whole market, and what SPY did in the following week at each level."""
    spy = bars[bars["symbol"] == "SPY"].assign(date=lambda x: pd.to_datetime(x["date"])).set_index("date")["close"]
    ret = np.log(spy).diff()
    vol = ret.rolling(20).std()
    f = pd.DataFrame({"above_200": spy > spy.rolling(200).mean(),
                      "trend_up": spy.rolling(50).mean() > spy.rolling(200).mean(),
                      "calm": vol < vol.rolling(252).median(),
                      "fwd": (spy.shift(-HORIZON) / spy - 1) * 100})
    f["breadth"] = w.groupby("date").apply(lambda g: (g["dist_sma_50"] > 0).mean(), include_groups=False) > 0.5
    f = f.reindex(dates)
    checks = ["above_200", "trend_up", "breadth", "calm"]
    f["level"] = f[checks].astype("boolean").fillna(False).astype(int).sum(axis=1)
    past = f[(f.index >= start) & f["fwd"].notna()]
    by_level = []
    for name, sel in (("3-4 of 4 risk-on", past["level"] >= 3), ("2 of 4, mixed", past["level"] == 2),
                      ("0-1 of 4, risk-off", past["level"] <= 1)):
        x = past.loc[sel, "fwd"]
        by_level.append({"level": name, "weeks": int(len(x)),
                         "spy_avg_week_pct": round(float(x.mean()), 3) if len(x) else None,
                         "spy_up_share": round(float((x > 0).mean()), 3) if len(x) else None})
    now = f.iloc[-1]
    return {"level": int(now["level"]), "checks": {c: bool(now[c]) for c in checks},
            "labels": {"above_200": "S&P 500 above its 200-day average", "trend_up": "50-day average above the 200-day",
                       "breadth": "Most stocks above their 50-day average", "calm": "Volatility below its usual level"},
            "record": by_level, "spy_up_share_all": round(float((past["fwd"] > 0).mean()), 3),
            "spy_avg_week_pct_all": round(float(past["fwd"].mean()), 3)}


def _row(r) -> dict:
    votes = {k: round(float(r[k]), 3) for k in AGENTS if pd.notna(r[k])}
    return {"symbol": r["symbol"], "close": round(float(r["close"]), 2), "score": round(float(r["score"]), 3),
            "week_change_pct": round(float(r["ret_5d"]), 2), "votes": votes,
            "bullish": [k for k, v in votes.items() if v >= 0.7], "bearish": [k for k, v in votes.items() if v <= 0.3]}


def build(session: Session, as_of: date) -> dict:
    fu.fetch_all(get_settings().sec_user_agent, refresh_days=6)
    bars = load_bars(session)
    bars = bars[bars["date"] <= as_of]  # nothing after the decision point
    d, coverage = add_fundamentals(build_dataset(bars, horizon=HORIZON), bars)
    t = pd.Timestamp(as_of)
    start = t - pd.DateOffset(years=TRACK_YEARS)
    w, dates = score_agents(d, t)
    w, agent_stats = judge(w, dates)
    today = w[w["date"] == t].copy()
    if len(today) < 300:  # the index has ~500 members; far fewer means missing prices, not a real list
        raise RuntimeError(f"only {len(today)} index members have data for {as_of}; not storing an outlook")
    today["rank"] = today["score"].rank(ascending=False, method="first").astype(int)
    track = w[(w["date"] >= start) & (w["date"] < t)]

    agents = []
    for k, (name, idea, _) in AGENTS.items():
        s = agent_stats.loc[k]
        agents.append({"key": k, "name": name, "idea": idea, "weight": round(float(s["weight"]), 3),
                       "ic": round(float(s["ic"]), 4), "ic_t": round(float(s["ic_t"]), 2),
                       "up": record(track, k, "up"), "down": record(track, k, "down")})

    cal = get_calendar("XNYS")
    ends = cal.sessions_in_range(t, t + pd.Timedelta(days=20))[HORIZON].date()
    up = [_row(r) for _, r in today.nlargest(K, "score").iterrows()]
    down = [_row(r) for _, r in today.nsmallest(K, "score").iterrows()]
    listed = {r["symbol"]: k for k, rows in (("up", up), ("down", down)) for r in rows}
    events = session.execute(select(Instrument.symbol, CorporateEvent.event_date, CorporateEvent.details)
                             .join(Instrument).where(Instrument.market == "US", CorporateEvent.kind == "earnings",
                                                     CorporateEvent.event_date > as_of, CorporateEvent.event_date <= ends)
                             .order_by(CorporateEvent.event_date)).all()
    members = set(today["symbol"])
    watch = [{"symbol": s, "earnings_date": str(day), "timing": (det or {}).get("timing"), "on_list": listed.get(s)}
             for s, day, det in events if s in members]
    stocks = {r["symbol"]: {**_row(r), "rank": int(r["rank"])} for _, r in today.iterrows()}
    return {
        "model_version": MODEL_VERSION, "as_of": str(as_of), "window_end": str(ends), "horizon_sessions": HORIZON,
        "made_at": datetime.now(timezone.utc).isoformat(), "stocks_scored": int(len(today)),
        "track_from": str(track["date"].min().date()), "track_to": str(track["date"].max().date()),
        "agents": agents, "judge": {"up": record(track, "score", "up"), "down": record(track, "score", "down")},
        "market": market_agent(bars, w, dates, start),
        "up": up, "down": down, "watch": watch[:12], "watch_total": len(watch), "stocks": stocks,
        "spy_close": _close(session, "SPY", as_of), "coverage": coverage,
        "disclaimer": "A statistical outlook, not investment advice. It is often wrong; see its track record.",
    }


def save(session: Session, payload: dict) -> Outlook:
    as_of = date.fromisoformat(payload["as_of"])
    row = session.scalar(select(Outlook).where(Outlook.as_of == as_of)) or Outlook(as_of=as_of)
    row.model_version, row.payload = payload.get("model_version", MODEL_VERSION), payload
    session.add(row)
    session.commit()
    return row


def due(session: Session, now: datetime) -> tuple[date | None, str | None]:
    as_of, why = week_end(session, now, strict=False)
    if as_of and session.scalar(select(Outlook.id).where(Outlook.as_of == as_of,
                                                         Outlook.model_version == MODEL_VERSION)):
        return None, f"outlook for {as_of} already stored"
    return as_of, why


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Weekly agent-panel outlook for the dashboard")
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
                as_of = args.as_of or week_end(session, now, strict=False)[0] or last_completed_session("XNYS", now)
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
