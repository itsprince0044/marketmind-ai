"""Headlines and the earnings / dividend calendar: fetch from public feeds, store, and read back.

Coverage (free sources only, nothing estimated):
  headlines      US + UK: Yahoo Finance RSS (per stock and market-wide). India: Google News search
                 (Yahoo's feed has no NSE news).
  earnings       US only: Nasdaq earnings calendar (upcoming).
  ex-dividend    US: Nasdaq dividend calendar (upcoming). All markets: Yahoo (past two years).
"""

import logging
import time
from datetime import date, datetime, timedelta

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.markets import MARKETS
from app.models import CorporateEvent, Headline, IngestionRun, Instrument
from app.providers.base import ProviderError
from app.providers.feeds import Feeds
from app.services.ingestion import finish_run
from app.services.validation import get_calendar

log = logging.getLogger(__name__)

NEWS_TTL = timedelta(minutes=15)
STOCK_NEWS_TTL = timedelta(hours=2)  # bulk refresh of every stock's feed: ~500 requests for the S&P 500
CALENDAR_TTL = timedelta(hours=12)
DAYS_AHEAD = 21  # upcoming window fetched from the Nasdaq calendar
PAUSE = 0.3  # seconds between feed requests in bulk refreshes
MARKET_FEED = {  # market-wide headlines
    "US": {"yahoo_ticker": "^GSPC"},
    "UK": {"yahoo_ticker": "^FTSE"},
    "IN": {"google_query": "Sensex OR Nifty stock market when:2d", "google_region": "IN"},
}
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

def refresh_headlines(session: Session, feeds: Feeds, market: str, now: datetime, symbol: str = "") -> int:
    """Fetch one feed (a stock's, or the market's when symbol is "") and store new headlines. Returns how many."""
    run = IngestionRun(provider="feeds", symbol=symbol or "_market", market=market, mode="headlines", started_at=now)
    try:
        if not symbol:
            source, items = feeds.headlines(**MARKET_FEED[market])
        elif market == "IN":
            name = feeds.yahoo_profile(yahoo_ticker(symbol, market))["name"] or symbol
            name = name.removesuffix(" Limited").removesuffix(" Ltd.").removesuffix(" Ltd")
            source, items = feeds.headlines(google_query=f'"{name}" share when:7d', google_region="IN")
        else:
            source, items = feeds.headlines(yahoo_ticker=yahoo_ticker(symbol, market))
        stored = 0
        if items:
            stored = len(session.execute(insert(Headline).values(
                [{"market": market, "symbol": symbol, "source": source} | i for i in items]
            ).on_conflict_do_nothing(index_elements=["market", "symbol", "url"]).returning(Headline.id)).all())
        run.provider, run.status, run.rows_received, run.rows_stored = source, "ok", len(items), stored
    except ProviderError as exc:
        run.status, run.error = "error", str(exc)[:500]
        finish_run(session, run)
        raise
    finish_run(session, run)
    return stored


def list_headlines(session: Session, market: str, symbol: str | None = None, limit: int = 50) -> list[dict]:
    """Newest first. With a symbol: that stock's headlines. Without: market-wide and every stock's, one row per link."""
    q = select(Headline).where(Headline.market == market)
    if symbol:
        q = q.where(Headline.symbol == symbol)
    out, seen = [], set()
    for h in session.scalars(q.order_by(Headline.published_at.desc()).limit(limit * 3)):
        if h.url in seen:
            continue
        seen.add(h.url)
        out.append({"id": h.id, "symbol": h.symbol or None, "title": h.title, "publisher": h.publisher,
                    "url": h.url, "published_at": h.published_at.isoformat(), "source": h.source})
        if len(out) == limit:
            break
    return out


# ---------- calendar ----------

def _upsert_events(session: Session, rows: list[dict]) -> int:
    # one row per key (Postgres refuses to upsert the same row twice in one statement); later rows win
    rows = list({(r["instrument_id"], r["kind"], r["event_date"]): r for r in rows}.values())
    if not rows:
        return 0
    stmt = insert(CorporateEvent).values(rows)
    return len(session.execute(stmt.on_conflict_do_update(
        index_elements=["instrument_id", "kind", "event_date"],
        set_={c: stmt.excluded[c] for c in ("amount", "details", "source", "fetched_at")}
    ).returning(CorporateEvent.id)).all())


def refresh_calendar(session: Session, feeds: Feeds, market: str, now: datetime) -> dict:
    """Past dividends (Yahoo) for every stored stock; for the US also the upcoming Nasdaq calendar."""
    run = IngestionRun(provider="feeds", symbol="_calendar", market=market, mode="calendar", started_at=now)
    ids = dict(session.execute(select(Instrument.symbol, Instrument.id).where(Instrument.market == market)).all())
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


def list_events(session: Session, market: str, start: date, end: date, symbol: str | None = None) -> list[dict]:
    q = (select(CorporateEvent, Instrument.symbol).join(Instrument)
         .where(Instrument.market == market, CorporateEvent.event_date.between(start, end)))
    if symbol:
        q = q.where(Instrument.symbol == symbol)
    return [{"symbol": sym, "kind": e.kind, "date": e.event_date, "amount": e.amount, "details": e.details,
             "source": e.source, "fetched_at": e.fetched_at.isoformat()}
            for e, sym in session.execute(q.order_by(CorporateEvent.event_date, Instrument.symbol))]
