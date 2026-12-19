import logging
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path as PathLib
from datetime import date, datetime, timedelta, timezone
from enum import StrEnum
from typing import Annotated, Literal

import anthropic
import httpx

import pandas as pd
from fastapi import Body, Depends, FastAPI, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import case, func, or_, select, tuple_
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import check_database, get_session, init_db
from app.models import IngestionRun, Instrument, PriceBar, User, UserSession
from app.providers.base import MarketDataProvider, ProviderError
from app.providers.sec_edgar import SecEdgarProvider
from app.providers.yahoo import market_provider
from app.forecasting.service import latest_backtests, live_performance, stock_forecast
from app.services.indicators import compute_indicators
from app.markets import MARKETS, UNSUPPORTED
from app.providers.feeds import Feeds
from app.services.feeds import (COVERAGE, NEWS_TTL, is_stale, last_refresh, list_events, list_headlines,
                                refresh_headlines)
from app.services.auth import AuthError, CodeRequired, admin_role, is_admin, login, login_code, logout, register, user_for_token
from app.services.ingestion import ingest_symbol
from app.services.news import CATEGORIES, ingest_news, list_news, needs_refresh
from app.services.scanner import SIGNALS, SORTABLE, Filters, scan
from app.services.validation import (CalendarCoverageError, get_calendar, last_completed_session,
                                     validate_daily_bars)

logging.basicConfig(level=get_settings().log_level)
log = logging.getLogger(__name__)

DISCLAIMER = "Historical market data and indicators for research only. Not investment advice."


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        init_db()
    except Exception as exc:  # keep the API up so /health can report the database problem
        log.error("database init failed: %s", type(exc).__name__)
    yield


# Readable without signing in: what the landing page needs, plus sign-up and sign-in themselves.
PUBLIC_PATHS = {"/health", "/api/v1/markets", "/api/v1/market/status", "/api/v1/market/summary",
                "/api/v1/auth/register", "/api/v1/auth/login", "/api/v1/auth/login/code", "/api/v1/email/unsubscribe"}


def require_user(request: Request, session: Annotated[Session, Depends(get_session)]) -> None:
    """Every endpoint outside PUBLIC_PATHS needs `Authorization: Bearer <session token>`."""
    if not get_settings().auth_required or request.url.path in PUBLIC_PATHS:
        return
    scheme, _, token = (request.headers.get("authorization") or "").partition(" ")
    user = user_for_token(session, token if scheme.lower() == "bearer" else None, datetime.now(timezone.utc))
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in to use MarketMind",
                            headers={"WWW-Authenticate": "Bearer"})
    request.state.user, request.state.token = user, token


def require_admin(request: Request, session: Annotated[Session, Depends(get_session)]) -> None:
    """Super-admin only. Always needs a real signed-in admin, even when AUTH_REQUIRED is off."""
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in to use MarketMind")
    if not is_admin(session, user):
        raise HTTPException(status_code=403, detail="Admins only")


app = FastAPI(
    title="MarketMind AI",
    version="0.3.0",
    description="Market data, scanner, news, forecasts and research for US, UK and Indian stocks.",
    lifespan=lifespan,
    dependencies=[Depends(require_user)],
)

MarketCode = Literal[tuple(MARKETS)]
SignalName = StrEnum("SignalName", list(SIGNALS))
SortField = StrEnum("SortField", SORTABLE)
NewsCategory = StrEnum("NewsCategory", list(CATEGORIES))
NewsLabel = Literal["bullish", "bearish", "uncertain"]


@lru_cache
def get_provider() -> MarketDataProvider | None:
    return market_provider(get_settings().twelvedata_api_key)


@lru_cache  # one shared client: keeps the SEC ticker list cached and the rate limit global
def get_sec_provider() -> SecEdgarProvider | None:
    try:
        return SecEdgarProvider(get_settings().sec_user_agent)
    except ProviderError:
        return None


@lru_cache
def get_claude() -> anthropic.AsyncAnthropic:
    """Uses ANTHROPIC_API_KEY from .env if set, otherwise the SDK's own lookup (environment, `ant auth login`)."""
    return anthropic.AsyncAnthropic(api_key=get_settings().anthropic_api_key or None)


@app.exception_handler(CalendarCoverageError)
def calendar_coverage(_: Request, exc: CalendarCoverageError) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "database": check_database()}


@app.exception_handler(AuthError)
def auth_error(_: Request, exc: AuthError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})


def _public_user(u) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name}


@app.post("/api/v1/auth/register", status_code=201)
def auth_register(
    session: Annotated[Session, Depends(get_session)],
    email: Annotated[str, Body(max_length=254)],
    password: Annotated[str, Body(max_length=200)],
    name: Annotated[str, Body(max_length=100)],
) -> dict:
    """Create an account. Sign in afterwards to get a session token."""
    return _public_user(register(session, email, password, name))


@app.post("/api/v1/auth/login")
def auth_login(
    session: Annotated[Session, Depends(get_session)],
    email: Annotated[str, Body(max_length=254)],
    password: Annotated[str, Body(max_length=200)],
) -> dict:
    """Returns a session token (shown once) for the `Authorization: Bearer` header, valid 30 days.

    Accounts with an authenticator (admins) get `{"code_required": true, "challenge": ...}` instead:
    send the challenge and the app's 6-digit code to /api/v1/auth/login/code within 5 minutes."""
    try:
        token, user, expires = login(session, email, password, datetime.now(timezone.utc))
    except CodeRequired as step:
        return {"code_required": True, "challenge": step.challenge}
    return {"token": token, "expires_at": expires.isoformat(), "user": _public_user(user)}


@app.post("/api/v1/auth/login/code")
def auth_login_code(
    session: Annotated[Session, Depends(get_session)],
    challenge: Annotated[str, Body(max_length=100)],
    code: Annotated[str, Body(max_length=10)],
) -> dict:
    """Second sign-in step: the challenge from /auth/login plus the authenticator code."""
    token, user, expires = login_code(session, challenge, code, datetime.now(timezone.utc))
    return {"token": token, "expires_at": expires.isoformat(), "user": _public_user(user)}


@app.get("/api/v1/auth/me")
def auth_me(request: Request, session: Annotated[Session, Depends(get_session)]) -> dict:
    if not hasattr(request.state, "user"):  # only when AUTH_REQUIRED is off
        raise HTTPException(status_code=401, detail="Not signed in")
    role = admin_role(session, request.state.user)
    return {**_public_user(request.state.user), "is_admin": role is not None, "role": role or "user"}


@app.get("/api/v1/admin/overview", dependencies=[Depends(require_admin)])
def admin_overview(session: Annotated[Session, Depends(get_session)]) -> dict:
    """Super-admin view: every account, and the health of each market's data pipeline."""
    now = datetime.now(timezone.utc)
    live = (select(UserSession.user_id, func.count().label("n")).where(UserSession.expires_at > now)
            .group_by(UserSession.user_id).subquery())
    users = session.execute(
        select(User, func.coalesce(live.c.n, 0)).outerjoin(live, live.c.user_id == User.id)
        .order_by(User.created_at.desc())).all()
    pipeline = []
    for code in MARKETS:
        runs = select(IngestionRun).where(IngestionRun.market == code)
        last_ok = session.scalar(runs.where(IngestionRun.status == "ok").order_by(IngestionRun.id.desc()).limit(1))
        errors = session.scalars(runs.where(IngestionRun.status == "error",
                                            IngestionRun.finished_at > now - timedelta(days=1))
                                 .order_by(IngestionRun.id.desc())).all()
        pipeline.append({
            "market": code,
            "instruments": session.scalar(select(func.count()).select_from(Instrument).where(Instrument.market == code)),
            "last_ok_at": last_ok.finished_at.isoformat() if last_ok else None,
            "errors_24h": len(errors),
            "recent_errors": [{"symbol": r.symbol, "at": r.finished_at.isoformat(), "report": r.report} for r in errors[:5]],
        })
    # shortcut: one role lookup per account; fine for a handful of accounts, join the role tables past a few hundred
    return {"users": [{"id": u.id, "email": u.email, "name": u.name, "created_at": u.created_at.isoformat(),
                       "role": admin_role(session, u) or "user", "live_sessions": k} for u, k in users],
            "pipeline": pipeline, "as_of": now.isoformat()}


@app.post("/api/v1/auth/logout", status_code=204)
def auth_logout(request: Request, session: Annotated[Session, Depends(get_session)]) -> None:
    if hasattr(request.state, "token"):
        logout(session, request.state.token)


@app.get("/api/v1/markets")
def markets() -> dict:
    """Supported markets, plus requested ones that can't be supported yet and why."""
    return {"supported": [{"code": m.code, "name": m.name, "calendar": m.calendar, "index_proxy": m.index_proxy,
                           "index_name": m.index_name, "data_source": m.data_source, "note": m.note}
                          for m in MARKETS.values()],
            "unsupported": UNSUPPORTED}


@app.get("/api/v1/market/status")
def market_status(market: MarketCode = "US") -> dict:
    """Exchange clock and session state, from the exchange calendar (holidays and half-days included)."""
    m = MARKETS[market]
    cal = get_calendar(m.calendar)
    now = datetime.now(timezone.utc)
    minute = pd.Timestamp(now).floor("min")
    out = {
        "market": market, "name": m.name, "calendar": m.calendar, "index_proxy": m.index_proxy,
        "index_name": m.index_name, "data_source": m.data_source, "note": m.note,
        "exchange_timezone": str(cal.tz), "exchange_time": now.astimezone(cal.tz).isoformat(),
        "calendar_ends": cal.last_session.date(), "data_type": "end_of_day",
    }
    try:
        out |= {"is_open": bool(cal.is_open_on_minute(minute)), "next_open": cal.next_open(minute).isoformat(),
                "next_close": cal.next_close(minute).isoformat(),
                "last_completed_session": last_completed_session(m.calendar, now), "calendar_warning": None}
    except (CalendarCoverageError, ValueError) as exc:  # past the calendar's end: clock unknown, say so
        out |= {"is_open": None, "next_open": None, "next_close": None, "last_completed_session": None,
                "calendar_warning": str(exc)}
    return out


@app.get("/api/v1/market/summary")
def market_summary_endpoint(session: Annotated[Session, Depends(get_session)], market: MarketCode = "US") -> dict:
    """Rule-based summary of the latest completed session: breadth, value flow, movers, attention, what to watch."""
    from app.services.summary import market_summary

    return market_summary(session, datetime.now(timezone.utc), market)


@app.get("/api/v1/outlook")
def outlook_endpoint(session: Annotated[Session, Depends(get_session)]) -> dict:
    """The latest weekly outlook (US only), with its 5-year track record. A statistical outlook, not advice."""
    from app.models import Outlook
    from app.studies.forward import week_end

    row = session.scalar(select(Outlook).order_by(Outlook.as_of.desc()).limit(1))
    if row is None:
        return {"available": False, "reason": "No outlook yet. It is built after each week's last close "
                                              "(python -m app.studies.outlook build)."}
    latest, _ = week_end(session, datetime.now(timezone.utc), strict=False)
    body = {k: v for k, v in row.payload.items() if k != "stocks"}  # per-stock votes: /api/v1/outlook/stock/{symbol}
    return {"available": True, "is_stale": bool(latest and latest > row.as_of), **body}


@app.get("/api/v1/outlook/stock/{symbol}")
def outlook_stock(session: Annotated[Session, Depends(get_session)],
                  symbol: Annotated[str, Path(pattern=r"^[A-Za-z0-9.\-]{1,10}$")]) -> dict:
    """What each prediction agent says about one S&P 500 stock this week."""
    from app.models import Outlook

    row = session.scalar(select(Outlook).order_by(Outlook.as_of.desc()).limit(1))
    stock = (row.payload.get("stocks") or {}).get(symbol.upper()) if row else None
    if stock is None:
        return {"available": False, "reason": "Agents only score S&P 500 members, once a week."}
    p = row.payload
    return {"available": True, "as_of": p["as_of"], "window_end": p["window_end"], "stocks_scored": p["stocks_scored"],
            "agents": [{k: a[k] for k in ("key", "name", "idea", "weight", "up")} for a in p["agents"]],
            "judge": p["judge"], "disclaimer": p["disclaimer"], **stock}


@lru_cache
def company_names() -> dict[tuple[str, str], str]:
    """(symbol, market) -> company name, from the '# Name | Sector' comments in the universe files."""
    names = {}
    for market, file in (("US", "us_sp500.txt"), ("UK", "uk_core.txt"), ("IN", "in_core.txt")):
        path = PathLib(__file__).parent.parent / "universe" / file
        for line in path.read_text().splitlines() if path.exists() else []:
            symbol, _, rest = line.partition("#")
            if symbol.strip() and rest.strip():
                names[(symbol.strip().upper(), market)] = rest.split("|")[0].strip()
    return names


@app.get("/api/v1/stocks")
def search_stocks(
    session: Annotated[Session, Depends(get_session)],
    q: Annotated[str, Query(pattern=r"^[A-Za-z0-9.&' \-]{1,40}$")],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    market: MarketCode | None = None,
) -> list[dict]:
    """Search stored instruments by symbol prefix or company name, in one market or all of them."""
    names, symbol, words = company_names(), q.strip().upper(), q.strip().lower()
    # one or two letters would match half of all names: those stay ticker-only
    by_name = [k for k, n in names.items() if len(words) >= 3 and words in n.lower()]
    match = Instrument.symbol.startswith(symbol) if symbol else Instrument.symbol == ""
    if by_name:
        match = or_(match, tuple_(Instrument.symbol, Instrument.market).in_(by_name))
    query = (select(Instrument.symbol, Instrument.market, Instrument.exchange, func.max(PriceBar.session_date))
             .join(PriceBar, isouter=True).where(match))
    if market:
        query = query.where(Instrument.market == market)
    # exact ticker first, then tickers that start with the text, then name matches
    rank = case((Instrument.symbol == symbol, 0), (Instrument.symbol.startswith(symbol), 1), else_=2)
    rows = session.execute(query.group_by(Instrument.id).order_by(rank, Instrument.symbol, Instrument.market).limit(limit)).all()
    return [{"symbol": s, "market": m, "exchange": e, "latest_session": d, "name": names.get((s, m))} for s, m, e, d in rows]


@app.get("/api/v1/stocks/{symbol}/daily")
def daily_history(
    symbol: Annotated[str, Path(pattern=r"^[A-Za-z0-9.\-]{1,10}$", description="US ticker, e.g. AAPL")],
    session: Annotated[Session, Depends(get_session)],
    provider: Annotated[MarketDataProvider | None, Depends(get_provider)],
    start_date: date | None = None,
    end_date: date | None = None,
    outputsize: Annotated[int, Query(ge=1, le=5000)] = 300,
    refresh: Annotated[bool, Query(description="false = serve stored data only, never call the provider")] = True,
    market: MarketCode = "US",
) -> dict:
    """Stored daily bars with indicators. Fetches from the provider first if the stored data is missing or stale."""
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=422, detail="start_date must be on or before end_date")
    symbol, now = symbol.upper(), datetime.now(timezone.utc)

    def stored_latest() -> date | None:
        return session.scalar(
            select(PriceBar.session_date).join(Instrument)
            .where(Instrument.symbol == symbol, Instrument.market == market)
            .order_by(PriceBar.session_date.desc()).limit(1)
        )

    latest, refresh_error = stored_latest(), None
    try:
        expected = last_completed_session(MARKETS[market].calendar, now)
    except CalendarCoverageError as exc:  # can't tell if stored data is current: serve it, flagged, no refresh
        expected, refresh_error, refresh = None, str(exc), False
    if not refresh:
        if latest is None:
            raise HTTPException(status_code=404, detail=f"{symbol} has no stored data")
    elif latest is None or latest < expected:
        if provider is None:
            refresh_error = "TWELVEDATA_API_KEY is not configured"
        else:
            try:
                ingest_symbol(session, provider, symbol, market, now)
            except ProviderError as exc:
                refresh_error = str(exc)
                if latest is None:
                    raise HTTPException(status_code=exc.status_code, detail=str(exc))
        latest = stored_latest()
    if latest is None:
        raise HTTPException(status_code=503, detail=refresh_error)

    inst = session.scalar(select(Instrument).where(Instrument.symbol == symbol, Instrument.market == market))
    query = select(PriceBar).where(PriceBar.instrument_id == inst.id).order_by(PriceBar.session_date)
    if end_date:
        query = query.where(PriceBar.session_date <= end_date)
    stored = session.scalars(query).all()

    # Re-validate stored rows: catches gaps and staleness in what we actually hold.
    rows = [{"date": b.session_date, "open": b.open, "high": b.high, "low": b.low,
             "close": b.close, "volume": b.volume} for b in stored]
    bars, report = validate_daily_bars(rows, inst.calendar_code, end=end_date, now=now)
    # indicators use the full stored history, then we slice, so the first returned bars aren't missing warm-up
    records = [r for r in compute_indicators(bars) if not start_date or r["date"] >= start_date][-outputsize:]

    last_run = session.scalar(
        select(IngestionRun).where(IngestionRun.symbol == symbol, IngestionRun.market == market)
        .order_by(IngestionRun.id.desc()).limit(1)
    )
    return {
        "meta": {
            "symbol": symbol,
            "exchange": inst.exchange,
            "mic_code": inst.mic_code,
            "currency": inst.currency,
            "exchange_timezone": inst.exchange_timezone,
            "source": stored[-1].source if stored else None,
            "data_type": "end_of_day",
            "price_adjustment": stored[-1].adjustment if stored else None,
            "served_at": now.isoformat(),
            "last_ingestion": last_run and {
                "finished_at": last_run.finished_at.isoformat(), "status": last_run.status,
                "mode": last_run.mode, "rows_rejected": last_run.rows_rejected, "error": last_run.error,
            },
            "refresh_error": refresh_error,
            "disclaimer": DISCLAIMER,
        },
        "validation": report.model_dump(mode="json"),
        "latest": records[-1] if records else None,
        "bars": records,
    }


@app.get("/api/v1/scanner")
def scanner(
    session: Annotated[Session, Depends(get_session)],
    filters: Annotated[Filters, Depends()],
    signal: SignalName | None = None,
    sort: SortField | None = None,
    order: Literal["asc", "desc"] | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    include_stale: bool = False,
    market: MarketCode = "US",
) -> dict:
    """Scan stored stocks in one market. Uses only data already ingested; run `python -m app.ingest` to update it."""
    result = scan(
        session, datetime.now(timezone.utc), market,
        signal=signal.value if signal else None, filters=filters,
        sort=sort.value if sort else None,
        ascending=None if order is None else order == "asc",
        limit=limit, include_stale=include_stale,
    )
    return result | {"data_type": "end_of_day", "disclaimer": DISCLAIMER}


@app.get("/api/v1/scanner/signals")
def scanner_signals() -> dict[str, str]:
    """Available scanner signals and what each one means."""
    return {name: sig.description for name, sig in SIGNALS.items()}


@app.get("/api/v1/news/categories")
def news_categories() -> dict[str, str]:
    """Event categories and what each one covers."""
    return {name: desc for name, (desc, _) in CATEGORIES.items()}


@app.get("/api/v1/news")
def news_feed(
    session: Annotated[Session, Depends(get_session)],
    category: NewsCategory | None = None,
    label: NewsLabel | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 30,
) -> dict:
    """Latest stored company events across US symbols, newest first. Never calls the SEC."""
    items = list_news(session, datetime.now(timezone.utc), category=category and category.value, label=label, limit=limit)
    return {"source": "SEC EDGAR", "items": items, "disclaimer": DISCLAIMER}


@app.get("/api/v1/stocks/{symbol}/news")
def stock_news(
    symbol: Annotated[str, Path(pattern=r"^[A-Za-z0-9.\-]{1,10}$")],
    session: Annotated[Session, Depends(get_session)],
    sec: Annotated[SecEdgarProvider | None, Depends(get_sec_provider)],
    category: NewsCategory | None = None,
    label: NewsLabel | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 30,
    refresh: bool = True,
    market: MarketCode = "US",
) -> dict:
    """Company events for one symbol. Fetches new SEC filings first if the last check is over 6 hours old."""
    symbol, now, refresh_error = symbol.upper(), datetime.now(timezone.utc), None
    if market != "US":  # a same-named US ticker is a different company; never show its filings here
        return {"symbol": symbol, "source": None, "items": [], "refresh_error": None, "disclaimer": DISCLAIMER,
                "unavailable": "Company events come from SEC EDGAR, which covers US-listed companies only. "
                               f"No filings source is connected for {MARKETS[market].name}."}
    if refresh and needs_refresh(session, symbol, now):
        if sec is None:
            refresh_error = "SEC_USER_AGENT is not configured"
        else:
            try:
                ingest_news(session, sec, symbol, now, max_new=40)  # small first fetch keeps the page fast
            except ProviderError as exc:
                refresh_error = str(exc)
    items = list_news(session, now, symbol=symbol, category=category and category.value, label=label, limit=limit)
    return {"symbol": symbol, "source": "SEC EDGAR", "items": items, "refresh_error": refresh_error,
            "disclaimer": DISCLAIMER}


@lru_cache
def get_feeds() -> Feeds:
    return Feeds()


@app.get("/api/v1/headlines")
def headlines(
    session: Annotated[Session, Depends(get_session)],
    feeds: Annotated[Feeds, Depends(get_feeds)],
    market: MarketCode = "US",
    symbol: Annotated[str | None, Query(pattern=r"^[A-Za-z0-9.\-]{1,10}$")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    refresh: bool = True,
) -> dict:
    """News headlines, newest first: one stock's, or the whole market's (market-wide plus every stored stock).
    Refreshes the requested feed first when it is over 15 minutes old; `python -m app.feeds` refreshes the rest."""
    symbol, now, refresh_error = symbol and symbol.upper(), datetime.now(timezone.utc), None
    scope = symbol or "_market"
    if refresh and is_stale(session, market, scope, "headlines", now, NEWS_TTL):
        try:
            refresh_headlines(session, feeds, market, now, symbol or "")
        except ProviderError as exc:
            refresh_error = str(exc)
    return {"market": market, "symbol": symbol, "items": list_headlines(session, market, symbol, limit),
            "refreshed_at": last_refresh(session, market, scope, "headlines"), "refresh_error": refresh_error,
            "note": "Headlines and links from public feeds (Yahoo Finance, Google News). MarketMind does not "
                    "check or rate them. Not investment advice."}


@app.get("/api/v1/calendar")
def calendar(
    session: Annotated[Session, Depends(get_session)],
    market: MarketCode = "US",
    symbol: Annotated[str | None, Query(pattern=r"^[A-Za-z0-9.\-]{1,10}$")] = None,
    days_back: Annotated[int, Query(ge=0, le=730)] = 30,
    days_ahead: Annotated[int, Query(ge=0, le=60)] = 21,
) -> dict:
    """Earnings and ex-dividend dates for stored stocks. Read-only: `python -m app.feeds` refreshes it."""
    today = datetime.now(timezone.utc).date()
    return {"market": market, "from": today - timedelta(days=days_back), "to": today + timedelta(days=days_ahead),
            "events": list_events(session, market, today - timedelta(days=days_back),
                                  today + timedelta(days=days_ahead), symbol and symbol.upper()),
            "refreshed_at": last_refresh(session, market, "_calendar", "calendar"), "coverage": COVERAGE[market],
            "disclaimer": DISCLAIMER}


@app.get("/api/v1/stocks/{symbol}/forecast")
def forecast(
    symbol: Annotated[str, Path(pattern=r"^[A-Za-z0-9.\-]{1,10}$")],
    session: Annotated[Session, Depends(get_session)],
    market: MarketCode = "US",
) -> dict:
    """Latest recorded next-session forecasts for a stock, with factors and the models' track records.
    Read-only: forecasts are only created by `python -m app.forecast predict`, before the target session."""
    return stock_forecast(session, symbol, datetime.now(timezone.utc), market)


@app.get("/api/v1/forecasts/performance")
def forecast_performance(
    session: Annotated[Session, Depends(get_session)],
    window: Annotated[int, Query(description="days: 7, 30, 90 or 365")] = 30,
    market: MarketCode = "US",
) -> dict:
    """Accuracy tracker: live forecasts scored against real outcomes, plus the latest walk-forward backtests."""
    if window not in (7, 30, 90, 365):  # Literal[int] doesn't coerce query strings, so check explicitly
        raise HTTPException(status_code=422, detail="window must be 7, 30, 90 or 365")
    now = datetime.now(timezone.utc)
    return {"market": market, "window_days": window, "live": live_performance(session, now, window, market=market),
            "backtest": latest_backtests(session, market), "disclaimer": DISCLAIMER}


@app.get("/api/v1/briefing")
def briefing(session: Annotated[Session, Depends(get_session)], market: MarketCode = "US") -> dict:
    """Today's briefing: the daily models' next-session leanings and ranges, the weekly agents' view and
    upcoming earnings, in plain words, each with its track record. Built from stored data: no AI cost."""
    from app.services.briefing import daily_briefing

    return daily_briefing(session, datetime.now(timezone.utc), market)


@app.get("/api/v1/stocks/{symbol}/note")
def stock_note_endpoint(
    symbol: Annotated[str, Path(pattern=r"^[A-Za-z0-9.\-]{1,10}$")],
    session: Annotated[Session, Depends(get_session)],
    market: MarketCode = "US",
) -> dict:
    """One stock in plain words: what happened, how unusual it was, what the models say with their record,
    what a normal day means in money, and upcoming earnings or dividends. Stored data only: no AI cost."""
    from app.services.briefing import stock_note

    return stock_note(session, symbol, datetime.now(timezone.utc), market)


@app.get("/api/v1/stocks/{symbol}/health")
def stock_health(symbol: Annotated[str, Path(pattern=r"^[A-Za-z0-9.\-]{1,10}$")],
                 session: Annotated[Session, Depends(get_session)], market: MarketCode = "US") -> dict:
    """A plain health snapshot: profit, growth, cash, debt, price vs profit, dividends, steadiness.
    From the company's last full fiscal year in SEC filings and stored prices. Facts, not a rating."""
    from app.services.insights import health
    return health(session, symbol, market)


@app.get("/api/v1/market/heatmap")
def market_heatmap(session: Annotated[Session, Depends(get_session)], market: MarketCode = "US") -> dict:
    """Latest session's moves grouped by industry (SEC codes), with a one-line meaning."""
    from app.services.insights import heatmap
    return heatmap(session, market)


@app.get("/api/v1/lists")
def lists(session: Annotated[Session, Depends(get_session)], market: MarketCode = "US") -> dict:
    """Starter lists: steady dividend payers, profitable and growing, insiders buying. Each says how it was picked."""
    from app.services.insights import starter_lists
    return starter_lists(session, datetime.now(timezone.utc), market)


@app.get("/api/v1/me/email-alerts")
def get_email_alerts(request: Request, session: Annotated[Session, Depends(get_session)]) -> dict:
    """Whether the daily watchlist email is on for this user, and whether the server can send email at all."""
    from app.email_alerts import configured, pref
    user = signed_in(request)
    return {"enabled": pref(session, user.id).enabled, "email": user.email, "configured": configured()}


@app.put("/api/v1/me/email-alerts")
def set_email_alerts(request: Request, session: Annotated[Session, Depends(get_session)],
                     enabled: Annotated[bool, Body(embed=True)]) -> dict:
    from app.email_alerts import configured, pref
    user = signed_in(request)
    p = pref(session, user.id)
    p.enabled = enabled
    session.commit()
    return {"enabled": p.enabled, "email": user.email, "configured": configured()}


@app.post("/api/v1/email/unsubscribe")
def email_unsubscribe(session: Annotated[Session, Depends(get_session)],
                      token: Annotated[str, Body(embed=True, min_length=20, max_length=64)]) -> dict:
    """Public: the link in every email. POST (a button press), so link scanners in mail apps can't unsubscribe."""
    from app.email_alerts import unsubscribe
    if not unsubscribe(session, token):
        raise HTTPException(status_code=404, detail="This unsubscribe link is not valid.")
    return {"ok": True}


def signed_in(request: Request):
    """The signed-in user; personal data (watchlist, practice) always needs one, even with AUTH_REQUIRED off."""
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in to use MarketMind")
    return user


@app.get("/api/v1/watchlist")
def get_watchlist(request: Request, session: Annotated[Session, Depends(get_session)], market: MarketCode = "US") -> dict:
    """The user's followed stocks with their latest move and next forecast, plus alerts: earnings and ex-dividend
    dates within a week, unusually big moves, and closes outside the forecast range."""
    from app.services.watchlist import watchlist
    return watchlist(session, signed_in(request).id, market, datetime.now(timezone.utc))


@app.get("/api/v1/watchlist/alerts/count")
def watchlist_alert_count(request: Request, session: Annotated[Session, Depends(get_session)]) -> dict:
    """How many watchlist alerts the user has across all markets (the menu badge). 0 when nobody is signed in,
    so the menu never bounces a page to sign-in (that would loop when AUTH_REQUIRED is off)."""
    from app.services.watchlist import alert_count
    user = getattr(request.state, "user", None)
    return {"count": alert_count(session, user.id, datetime.now(timezone.utc)) if user else 0}


@app.post("/api/v1/watchlist", status_code=204)
def watch(request: Request, session: Annotated[Session, Depends(get_session)],
          symbol: Annotated[str, Body(pattern=r"^[A-Za-z0-9.\-]{1,10}$")], market: Annotated[MarketCode, Body()] = "US") -> None:
    from app.services.watchlist import WatchError, add
    try:
        add(session, signed_in(request).id, market, symbol)
    except WatchError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@app.delete("/api/v1/watchlist/{market}/{symbol}", status_code=204)
def unwatch(request: Request, session: Annotated[Session, Depends(get_session)], market: MarketCode,
            symbol: Annotated[str, Path(pattern=r"^[A-Za-z0-9.\-]{1,10}$")]) -> None:
    from app.services.watchlist import remove
    remove(session, signed_in(request).id, market, symbol)


@app.get("/api/v1/practice")
def get_practice(request: Request, session: Annotated[Session, Depends(get_session)], market: MarketCode = "US") -> dict:
    """The user's practice portfolio (pretend money, real stored prices): cash, positions, gains, how much a normal
    day swings each position, the index bought on the start day for comparison, and every trade with what the
    models said when it was made."""
    from app.services.practice import portfolio
    return portfolio(session, signed_in(request).id, market, datetime.now(timezone.utc))


@app.post("/api/v1/practice/trade")
def practice_trade(request: Request, session: Annotated[Session, Depends(get_session)],
                   symbol: Annotated[str, Body(pattern=r"^[A-Za-z0-9.\-]{1,10}$")],
                   side: Annotated[Literal["buy", "sell"], Body()], market: Annotated[MarketCode, Body()] = "US",
                   amount: Annotated[float | None, Body(gt=0, le=1e9)] = None,
                   shares: Annotated[float | None, Body(gt=0, le=1e9)] = None) -> dict:
    """Buy with an amount of pretend money, or sell shares (all of them when no number is given)."""
    from app.services.practice import PracticeError, portfolio, trade
    user, now = signed_in(request), datetime.now(timezone.utc)
    try:
        trade(session, user.id, market, symbol, side, now, amount=amount, shares=shares)
    except PracticeError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return portfolio(session, user.id, market, now)


@app.post("/api/v1/practice/reset", status_code=204)
def practice_reset(request: Request, session: Annotated[Session, Depends(get_session)],
                   market: Annotated[MarketCode, Body(embed=True)] = "US") -> None:
    """Start over with fresh pretend cash; past practice trades for this market are deleted."""
    from app.services.practice import reset
    reset(session, signed_in(request).id, market)


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


DAILY_QUESTIONS = 40  # per user: each question costs Anthropic tokens
_asked: dict[tuple[int, date], int] = {}  # shortcut: in-memory, resets on restart; store in the database before going public


@app.post("/api/v1/assistant")
async def research_assistant(
    request: Request,
    question: Annotated[str, Body(min_length=3, max_length=2000)],
    client: Annotated[anthropic.AsyncAnthropic, Depends(get_claude)],
    history: Annotated[list[ChatTurn], Body(max_length=20)] = [],
) -> dict:
    """Chat with Mind, MarketMind's assistant: it answers from MarketMind's own tools (stored data only) and the
    response lists every tool call it made. `history` holds the earlier turns of this chat. Costs Anthropic tokens."""
    user = getattr(request.state, "user", None)
    if user is not None:
        key = (user.id, datetime.now(timezone.utc).date())
        if _asked.get(key, 0) >= DAILY_QUESTIONS:
            raise HTTPException(status_code=429, detail=f"Daily limit of {DAILY_QUESTIONS} questions reached; it resets at 00:00 UTC.")
        _asked[key] = _asked.get(key, 0) + 1
    from app.research.assistant import ask  # imported here: the research tools import this module

    settings = get_settings()
    if settings.gemini_api_key and not settings.anthropic_api_key:  # free-tier fallback
        from app.research.gemini import GeminiError, ask_gemini
        try:
            async with httpx.AsyncClient() as http:
                return await ask_gemini(http, settings.gemini_api_key, settings.gemini_model, question,
                                        [t.model_dump() for t in history])
        except GeminiError as exc:
            if exc.status == 429:
                raise HTTPException(status_code=503, detail="Gemini free-tier limit reached; try again later")
            if exc.status in (400, 401, 403) and "key" in str(exc).lower():
                raise HTTPException(status_code=503, detail="Gemini API key invalid: check GEMINI_API_KEY in backend/.env")
            raise HTTPException(status_code=502, detail=f"Gemini API error {exc.status}: {exc}")
        except httpx.HTTPError:
            raise HTTPException(status_code=502, detail="Could not reach the Gemini API")

    # shortcut: tools run synchronous DB queries on the event loop; fine for one local user,
    # move them to a thread pool before serving concurrent users.
    try:
        return await ask(client, question, [t.model_dump() for t in history])
    except TypeError as exc:  # the SDK raises TypeError when it finds no credentials at all
        if "authentication" not in str(exc):
            raise
        raise HTTPException(status_code=503, detail="Anthropic API key not configured: set ANTHROPIC_API_KEY in backend/.env")
    except anthropic.AuthenticationError:
        raise HTTPException(status_code=503, detail="Anthropic API key missing or invalid: set ANTHROPIC_API_KEY in backend/.env")
    except anthropic.RateLimitError:
        raise HTTPException(status_code=503, detail="Anthropic rate limit reached; try again shortly")
    except anthropic.APIStatusError as exc:
        raise HTTPException(status_code=502, detail=f"Anthropic API error {exc.status_code}")
    except anthropic.APIConnectionError:
        raise HTTPException(status_code=502, detail="Could not reach the Anthropic API")
