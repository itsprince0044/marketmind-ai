"""Headlines and the earnings / dividend calendar: fetch from public feeds, store, and read back.

Coverage (free sources only, nothing estimated):
  headlines      US + UK: Yahoo Finance RSS (per stock and market-wide). India: Google News search
                 (Yahoo's feed has no NSE news).
  earnings       US only: Nasdaq earnings calendar (upcoming).
  ex-dividend    US: Nasdaq dividend calendar (upcoming). All markets: Yahoo (past two years).
"""

import logging
import re
import time
from datetime import date, datetime, timedelta

import pandas as pd
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.markets import MARKETS
from app.models import CorporateEvent, Headline, IngestionRun, Instrument, Outlook, PriceBar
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


IMAGE_BATCH = 150  # articles checked for a picture per hourly run (~1 s each)
LOGO_USES = 3  # one picture on this many different articles is the publisher's logo, not a photo
TICKER_IN_TITLE = re.compile(r"\((?:[A-Z]+:\s?)?([A-Z][A-Z.\-]{0,5})\)")  # "(GATX)", "(NYSE:GATX)"


def fill_images(session: Session, feeds: Feeds, market: str, now: datetime, limit: int = IMAGE_BATCH) -> int:
    """Look up the picture of the newest headlines not checked yet. Google News links are redirects: skipped.
    Returns how many pictures were found."""
    rows = session.execute(select(Headline.id, Headline.url).where(
        Headline.market == market, Headline.image_url.is_(None), Headline.source != "google_news",
        Headline.published_at >= now - timedelta(days=3)).order_by(Headline.published_at.desc()).limit(limit)).all()
    session.commit()  # no transaction stays open during the page fetches: it would block other writers
    found, done = 0, {}
    for _, url in rows:
        if url not in done:  # the same article is often stored once per stock it mentions
            time.sleep(PAUSE)
            try:
                done[url] = feeds.og_image(url)
            except ProviderError:
                done[url] = ""
            found += bool(done[url])
    for url, image in done.items():
        session.execute(update(Headline).where(Headline.url == url, Headline.image_url.is_(None)).values(image_url=image))
    session.commit()
    return found


def list_headlines(session: Session, market: str, symbol: str | None = None, limit: int = 50) -> list[dict]:
    """Newest first. With a symbol: that stock's headlines. Without: market-wide and every stock's, one row per link.
    Each story carries its stock's last daily move, the agents' latest votes and a nearby earnings date."""
    q = select(Headline).where(Headline.market == market)
    if symbol:
        q = q.where(Headline.symbol == symbol)
    rows = session.scalars(q.order_by(Headline.published_at.desc()).limit(limit * 3)).all()
    stock_of: dict[str, str] = {}  # url -> a stock it was stored under (market rows are also often in a stock feed)
    for url, s in session.execute(select(Headline.url, Headline.symbol).where(
            Headline.market == market, Headline.symbol != "", Headline.url.in_({h.url for h in rows}))):
        stock_of.setdefault(url, s)
    tracked = set(session.scalars(select(Instrument.symbol).where(Instrument.market == market)))
    out, seen = [], set()
    for h in rows:
        if h.url in seen:
            continue
        seen.add(h.url)
        named = [t for t in TICKER_IN_TITLE.findall(h.title) if t in tracked]
        out.append({"id": h.id, "symbol": h.symbol or stock_of.get(h.url) or (named[0] if named else None),
                    "title": h.title, "publisher": h.publisher, "url": h.url,
                    "published_at": h.published_at.isoformat(), "source": h.source, "image_url": h.image_url or None})
        if len(out) == limit:
            break
    images = {i["image_url"] for i in out if i["image_url"]}
    logos = set(session.scalars(select(Headline.image_url).where(Headline.image_url.in_(images))
                                .group_by(Headline.image_url)
                                .having(func.count(Headline.url.distinct()) >= LOGO_USES))) if images else set()
    ctx = story_context(session, market, {i["symbol"] for i in out if i["symbol"]})
    for i in out:
        if i["image_url"] in logos:
            i["image_url"] = None
        i.update(ctx.get(i["symbol"], {}))
    return out


def story_context(session: Session, market: str, symbols: set[str]) -> dict[str, dict]:
    """symbol -> {move, agents, earnings}: facts already stored, nothing new is predicted here."""
    if not symbols:
        return {}
    out: dict[str, dict] = {s: {} for s in symbols}
    n = func.row_number().over(partition_by=PriceBar.instrument_id, order_by=PriceBar.session_date.desc()).label("n")
    bars = select(Instrument.symbol, PriceBar.session_date, PriceBar.close, n).join(Instrument).where(
        Instrument.market == market, Instrument.symbol.in_(symbols)).subquery()
    last: dict[str, list] = {}
    for s, day, close, _ in session.execute(select(bars).where(bars.c.n <= 2).order_by(bars.c.n)):
        last.setdefault(s, []).append((day, close))
    for s, rows in last.items():
        if len(rows) == 2 and rows[1][1]:
            out[s]["move"] = {"session": str(rows[0][0]), "change_pct": round((rows[0][1] / rows[1][1] - 1) * 100, 2)}
    if market == "US":
        row = session.scalar(select(Outlook).order_by(Outlook.as_of.desc()).limit(1))
        stocks = (row.payload.get("stocks") or {}) if row else {}
        total = len(row.payload.get("agents") or []) if row else 0
        for s in symbols & stocks.keys():
            out[s]["agents"] = {"as_of": str(row.as_of), "total": total,
                                "bullish": len(stocks[s]["bullish"]), "bearish": len(stocks[s]["bearish"])}
    today = date.today()
    for s, day in session.execute(select(Instrument.symbol, CorporateEvent.event_date).join(Instrument).where(
            Instrument.market == market, Instrument.symbol.in_(symbols), CorporateEvent.kind == "earnings",
            CorporateEvent.event_date.between(today - timedelta(days=3), today + timedelta(days=7)))):
        out[s]["earnings"] = str(day)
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
