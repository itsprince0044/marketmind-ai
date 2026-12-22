"""Headlines and the earnings / dividend calendar: fetch from public feeds, store, and read back.

Coverage (free sources only, nothing estimated):
  headlines      US + UK: Yahoo Finance RSS (per stock and market-wide). India: Google News search
                 (Yahoo's feed has no NSE news).
  earnings       US only: Nasdaq earnings calendar (upcoming).
  results        US only: when each results report came out, from SEC 8-K filings (item 2.02), stored as the
                 session whose prices react to it.
  ex-dividend    US: Nasdaq dividend calendar (upcoming). All markets: Yahoo (past two years).
"""

import logging
import time
from datetime import date, datetime, timedelta

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.markets import MACRO, MARKETS
from app.models import CorporateEvent, IngestionRun, Instrument
from app.providers.base import ProviderError
from app.providers.feeds import Feeds
from app.services.ingestion import finish_run
from app.services.validation import get_calendar

log = logging.getLogger(__name__)

CALENDAR_TTL = timedelta(hours=12)
DAYS_AHEAD = 21  # upcoming window fetched from the Nasdaq calendar
PAUSE = 0.3  # seconds between feed requests in bulk refreshes
COVERAGE = {
    "US": "Upcoming earnings and ex-dividend dates from the Nasdaq calendar; past ex-dividend dates from Yahoo Finance.",
    "UK": "No free source for upcoming UK earnings or dividend dates. Past ex-dividend dates from Yahoo Finance.",
    "IN": "No free source for upcoming Indian earnings or dividend dates. Past ex-dividend dates from Yahoo Finance.",
}
TIMING = {"time-pre-market": "before the open", "time-after-hours": "after the close"}


def yahoo_ticker(symbol: str, market: str) -> str:
    return symbol.replace(".", "-") + MARKETS[market].provider_params.get("yahoo_suffix", "")


def last_refresh(session: Session, market: str, scope: str, mode: str) -> datetime | None:
    return session.scalar(select(IngestionRun.finished_at).where(
        IngestionRun.market == market, IngestionRun.symbol == scope, IngestionRun.mode == mode,
        IngestionRun.status == "ok").order_by(IngestionRun.id.desc()).limit(1))


def is_stale(session: Session, market: str, scope: str, mode: str, now: datetime, ttl: timedelta) -> bool:
    last = last_refresh(session, market, scope, mode)
    return last is None or now - last > ttl


# ---------- headlines ----------

def _upsert_events(session: Session, rows: list[dict]) -> int:
    # one row per key (Postgres refuses to upsert the same row twice in one statement); later rows win
    rows = list({(r["instrument_id"], r["kind"], r["event_date"]): r for r in rows}.values())
    stored = 0
    for i in range(0, len(rows), 5000):  # Postgres takes at most 65,535 values per statement (7 per row here)
        stmt = insert(CorporateEvent).values(rows[i:i + 5000])
        stored += len(session.execute(stmt.on_conflict_do_update(
            index_elements=["instrument_id", "kind", "event_date"],
            set_={c: stmt.excluded[c] for c in ("amount", "details", "source", "fetched_at")}
        ).returning(CorporateEvent.id)).all())
    return stored


def refresh_calendar(session: Session, feeds: Feeds, market: str, now: datetime) -> dict:
    """Past dividends (Yahoo) for every stored stock; for the US also the upcoming Nasdaq calendar."""
    run = IngestionRun(provider="feeds", symbol="_calendar", market=market, mode="calendar", started_at=now)
    ids = dict(session.execute(select(Instrument.symbol, Instrument.id).where(
        Instrument.market == market, Instrument.symbol.not_in(MACRO))).all())  # VIX and yields have no dividends
    rows, failed = [], []
    for i, (symbol, inst_id) in enumerate(sorted(ids.items())):
        time.sleep(PAUSE if i else 0)
        try:
            prof = feeds.yahoo_profile(yahoo_ticker(symbol, market))
        except ProviderError as exc:
            failed.append(f"{symbol}: {exc}")
            continue
        rows += [{"instrument_id": inst_id, "kind": "ex_dividend", "event_date": d["date"], "amount": d["amount"],
                  "details": {"currency": prof["currency"]}, "source": "yahoo", "fetched_at": now} for d in prof["dividends"]]

    if market == "US":
        cal = get_calendar(MARKETS[market].calendar)
        start = now.date()
        days = [s.date() for s in cal.sessions_in_range(pd.Timestamp(start), pd.Timestamp(start + timedelta(DAYS_AHEAD)))]
        upcoming = []
        for day in days:
            for kind in ("earnings", "dividends"):
                time.sleep(PAUSE)
                try:
                    found = feeds.nasdaq_calendar(kind, day)
                except ProviderError as exc:
                    failed.append(f"nasdaq {kind} {day}: {exc}")
                    continue
                upcoming += [_nasdaq_row(kind, day, r, ids[r["symbol"]], now) for r in found
                             if r.get("symbol") in ids]
        if days and not any(f.startswith("nasdaq") for f in failed):
            # dates move: replace the whole fetched window so a rescheduled report doesn't linger on its old date
            session.execute(delete(CorporateEvent).where(
                CorporateEvent.source == "nasdaq", CorporateEvent.instrument_id.in_(ids.values()),
                CorporateEvent.event_date.between(days[0], days[-1])))
        rows += upcoming

    stored = _upsert_events(session, rows)
    run.status = "ok" if ids and len(failed) < len(ids) else "error"
    run.rows_received, run.rows_stored = len(rows), stored
    run.error = "; ".join(failed)[:500] or None
    finish_run(session, run)
    return {"stored": stored, "failed": failed}


def _nasdaq_row(kind: str, day: date, r: dict, inst_id: int, now: datetime) -> dict:
    if kind == "earnings":
        details = {"timing": TIMING.get(r.get("time")), "fiscal_quarter": r.get("fiscalQuarterEnding") or None,
                   "eps_forecast": r.get("epsForecast") or None, "analysts": r.get("noOfEsts") or None}
        return {"instrument_id": inst_id, "kind": "earnings", "event_date": day, "amount": None,
                "details": details, "source": "nasdaq", "fetched_at": now}
    details = {"currency": "USD", "payment_date": _us_date(r.get("payment_Date")),
               "record_date": _us_date(r.get("record_Date")), "announced": _us_date(r.get("announcement_Date"))}
    return {"instrument_id": inst_id, "kind": "ex_dividend", "event_date": day,
            "amount": r.get("dividend_Rate"), "details": details, "source": "nasdaq", "fetched_at": now}


def _us_date(s: str | None) -> str | None:
    try:
        return datetime.strptime(s, "%m/%d/%Y").date().isoformat() if s else None
    except ValueError:
        return None


RESULTS_YEARS = 11  # history kept for the calm/wild model: it learns from 5 years and is tested on the 5 after


def reaction_session(accepted: str, calendar_code: str = "XNYS") -> date:
    """The session whose prices first react to a filing accepted at `accepted` (ISO time): that session if it came
    before the open, otherwise the next one."""
    cal = get_calendar(calendar_code)
    t = pd.Timestamp(accepted)
    t = (t.tz_localize("UTC") if t.tzinfo is None else t).tz_convert(cal.tz)
    day = pd.Timestamp(t.date())
    if cal.is_session(day) and t < cal.session_open(day).tz_convert(cal.tz):
        return day.date()
    return cal.date_to_session(day + pd.Timedelta(days=1), direction="next").date()


def refresh_results(session: Session, sec, market: str = "US", now: datetime | None = None) -> dict:
    """Store when each company's results came out (SEC 8-K item 2.02). The newest filings each run; a stock with no
    stored results also gets RESULTS_YEARS of older ones."""
    now = now or datetime.now()
    ids = dict(session.execute(select(Instrument.symbol, Instrument.id).where(
        Instrument.market == market, Instrument.symbol.not_in(MACRO))).all())
    known = set(session.scalars(select(CorporateEvent.instrument_id).where(CorporateEvent.kind == "results")).all())
    cal = MARKETS[market].calendar
    rows, failed = [], []
    for symbol, inst_id in sorted(ids.items()):
        try:
            cik, _ = sec.company_for(symbol)
            sub = sec.submissions(cik)
            pages = [sub["filings"]["recent"]]
            if inst_id not in known:
                oldest = (now - timedelta(days=366 * RESULTS_YEARS)).date().isoformat()
                pages += [sec._get("https://data.sec.gov/submissions/" + f["name"]).json()
                          for f in sub["filings"].get("files", []) if f["filingTo"] >= oldest]
        except ProviderError as exc:
            failed.append(f"{symbol}: {exc}")
            continue
        for p in pages:
            for form, items, accepted in zip(p["form"], p["items"], p["acceptanceDateTime"]):
                if form == "8-K" and "2.02" in (items or "").split(","):
                    rows.append({"instrument_id": inst_id, "kind": "results", "event_date": reaction_session(accepted, cal),
                                 "amount": None, "details": {"filed": accepted}, "source": "sec", "fetched_at": now})
    stored = _upsert_events(session, rows)
    session.commit()
    return {"stored": stored, "failed": failed}


def list_events(session: Session, market: str, start: date, end: date, symbol: str | None = None) -> list[dict]:
    q = (select(CorporateEvent, Instrument.symbol).join(Instrument)
         .where(Instrument.market == market, CorporateEvent.event_date.between(start, end)))
    if symbol:
        q = q.where(Instrument.symbol == symbol)
    return [{"symbol": sym, "kind": e.kind, "date": e.event_date, "amount": e.amount, "details": e.details,
             "source": e.source, "fetched_at": e.fetched_at.isoformat()}
            for e, sym in session.execute(q.order_by(CorporateEvent.event_date, Instrument.symbol))]
