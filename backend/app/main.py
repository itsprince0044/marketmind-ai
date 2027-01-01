import logging
from contextlib import asynccontextmanager
from functools import lru_cache
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

import pandas as pd
from fastapi import Body, Depends, FastAPI, HTTPException, Path, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import case, func, or_, select, tuple_
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import check_database, get_session, init_db
from app.forecasting.models import horizon_of
from app.models import IngestionRun, Instrument, ModelRun, Prediction, PredictionOutcome, PriceBar, User, UserSession
from app.providers.base import MarketDataProvider, ProviderError
from app.providers.yahoo import market_provider
from app.forecasting.factors import factor_board
from app.forecasting.service import (MyStocksError, add_my_stock, latest_backtests, latest_factor_study, live_paper,
                                     live_performance, move_record, my_stocks, primary_model, recent_record, remove_my_stock,
                                     stock_forecast, strong_businesses, todays_predictions)
from app.services.indicators import compute_indicators
from app.markets import MARKETS, UNSUPPORTED
from app.services.auth import AuthError, CodeRequired, admin_role, is_admin, login, login_code, logout, register, user_for_token
from app.services.ingestion import ingest_symbol
from app.services.companies import listings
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
PUBLIC_PATHS = {"/health", "/api/v1/markets", "/api/v1/market/status",
                "/api/v1/auth/register", "/api/v1/auth/login", "/api/v1/auth/login/code"}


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
    description="Daily stock predictions, the factors behind them, and their track record.",
    lifespan=lifespan,
    dependencies=[Depends(require_user)],
)
app.add_middleware(GZipMiddleware, minimum_size=1000)  # the big JSON pages shrink ~10x through the tunnel

_answers: dict = {}


def remembered(session: Session, key: tuple, make):
    """The last answer for `key` until a forecast, a checked result or a test run is added (or 10 minutes pass:
    some text depends on the time of day)."""
    stamp = (session.scalar(select(func.max(Prediction.id))), session.scalar(select(func.count(PredictionOutcome.prediction_id))),
             session.scalar(select(func.max(ModelRun.id))), datetime.now(timezone.utc).timestamp() // 600)
    if (hit := _answers.get(key)) and hit[0] == stamp:
        return hit[1]
    answer = make()
    _answers[key] = (stamp, answer)
    return answer

MarketCode = Literal[tuple(MARKETS)]


@lru_cache
def get_provider() -> MarketDataProvider | None:
    return market_provider(get_settings().twelvedata_api_key)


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


@app.get("/api/v1/stocks")
def search_stocks(
    session: Annotated[Session, Depends(get_session)],
    q: Annotated[str, Query(pattern=r"^[A-Za-z0-9.&' \-]{1,40}$")],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    market: MarketCode | None = None,
) -> list[dict]:
    """Search stored instruments by symbol prefix or company name, in one market or all of them."""
    names, symbol, words = {k: n for k, (n, _) in listings().items()}, q.strip().upper(), q.strip().lower()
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
    horizon: Literal["oc", "1d", "5d"] = "1d",
) -> dict:
    """Accuracy tracker: live forecasts scored against real outcomes, plus the latest walk-forward backtests."""
    if window not in (7, 30, 90, 365):  # Literal[int] doesn't coerce query strings, so check explicitly
        raise HTTPException(status_code=422, detail="window must be 7, 30, 90 or 365")
    def make() -> dict:
        now, backtest = datetime.now(timezone.utc), latest_backtests(session, market)
        primary = primary_model(backtest, horizon)
        recent_model, recent = recent_record(session, primary, market)
        page = lambda v: horizon_of(v) == horizon and v.endswith(primary[primary.rfind("-"):])  # noqa: E731
        shown = {v: m if page(v) else {k: x for k, x in m.items() if k != "by_symbol"}  # the page shows per-stock
                 for v, m in backtest.items()}                                         # tables for these only
        return {"market": market, "window_days": window, "horizon": horizon,
                "live": live_performance(session, now, window, market=market),
                "backtest": shown, "primary": primary, "recent": recent, "recent_model": recent_model,
                "move_record": move_record(session, backtest, market),
                "disclaimer": DISCLAIMER}
    return remembered(session, ("performance", window, market, horizon), make)


@app.get("/api/v1/predictions")
def predictions(session: Annotated[Session, Depends(get_session)], horizon: Literal["oc", "1d", "5d"] = "oc",
                market: MarketCode = "US") -> dict:
    """Today's forecast for every stock from the best model of one type: 'oc' = buy at the open, sell at the
    close; '1d' = from the last close to the next close. Most likely to rise first."""
    return remembered(session, ("predictions", market, horizon),
                      lambda: todays_predictions(session, datetime.now(timezone.utc), market, horizon))


@app.get("/api/v1/paper")
def paper(session: Annotated[Session, Depends(get_session)], market: MarketCode = "US") -> dict:
    """The model's pretend $100,000: every trade it would have made on its checked forecasts, and its backtest."""
    return live_paper(session, market)


@app.get("/api/v1/longterm")
def longterm(session: Annotated[Session, Depends(get_session)], market: MarketCode = "US") -> dict:
    """Companies whose newest SEC filings pass simple business-strength checks. Facts, not a forecast."""
    return strong_businesses(session, market)


def signed_in(request: Request):
    """The signed-in user; personal data always needs one, even with AUTH_REQUIRED off."""
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in to use MarketMind")
    return user


@app.get("/api/v1/mystocks")
def get_my_stocks(request: Request, session: Annotated[Session, Depends(get_session)], market: MarketCode = "US",
                  symbols: Annotated[str | None, Query(pattern=r"^([A-Za-z0-9.\-]{1,10}(,[A-Za-z0-9.\-]{1,10}){0,19})?$")] = None) -> dict:
    """The stocks the user holds, with today's chance and trend for each, and an alert when a wild day looks likely.
    Guests pass their list (kept in their browser) as `symbols`, up to 20, and need no sign-in."""
    if symbols is not None:
        return my_stocks(session, None, market, symbols=symbols.split(","))
    return my_stocks(session, signed_in(request).id, market)


@app.post("/api/v1/mystocks", status_code=204)
def add_stock(request: Request, session: Annotated[Session, Depends(get_session)],
              symbol: Annotated[str, Body(embed=True, pattern=r"^[A-Za-z0-9.\-]{1,10}$")]) -> None:
    try:
        add_my_stock(session, signed_in(request).id, symbol)
    except MyStocksError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@app.delete("/api/v1/mystocks/{symbol}", status_code=204)
def remove_stock(request: Request, session: Annotated[Session, Depends(get_session)],
                 symbol: Annotated[str, Path(pattern=r"^[A-Za-z0-9.\-]{1,10}$")]) -> None:
    remove_my_stock(session, signed_in(request).id, symbol)


@app.get("/api/v1/factors")
def factors(session: Annotated[Session, Depends(get_session)], market: MarketCode = "US") -> dict:
    """The common factors that move share prices: which ones the model uses, and whether each helped in testing."""
    return factor_board(latest_factor_study(session, market))
