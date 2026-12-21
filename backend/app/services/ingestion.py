"""Fetch daily bars from a provider, validate them, and store them with an audit record."""

import logging
from datetime import datetime, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.markets import MACRO, MARKETS
from app.models import IngestionRun, Instrument, PriceBar
from app.providers.base import MarketDataProvider, ProviderError
from app.services.validation import validate_daily_bars

log = logging.getLogger(__name__)

OVERLAP_SESSIONS = 5  # re-fetch this many stored sessions to detect splits/corrections
MAX_CLOSE_DRIFT = 0.005  # 0.5%: stored vs re-fetched close beyond this means history was adjusted
MAX_JUMP = 4  # a close 4x up or down in one session is a provider error (a missed split or unit change)


def trim_broken_history(bars: list) -> list:
    """Keep only the bars after the last impossible one-day jump: prices before it are on a different scale.
    shortcut: a real 75% drop (KDP's 2018 special dividend) also cuts the older history, if loaded in full after it."""
    for i in range(len(bars) - 1, 0, -1):
        if not 1 / MAX_JUMP < bars[i].close / bars[i - 1].close < MAX_JUMP:
            return bars[i:]
    return bars


def get_or_create_instrument(session: Session, symbol: str, market: str) -> Instrument:
    inst = session.scalar(select(Instrument).where(Instrument.symbol == symbol, Instrument.market == market))
    if inst is None:
        inst = Instrument(symbol=symbol, market=market, calendar_code=MARKETS[market].calendar)
        session.add(inst)
        session.flush()
    return inst


def ingest_symbol(
    session: Session, provider: MarketDataProvider, symbol: str, market: str = "US", now: datetime | None = None
) -> IngestionRun:
    """Bring one symbol's stored history up to date.

    Provider failures are recorded in ingestion_runs first, then re-raised as ProviderError.
    """
    now = now or datetime.now(timezone.utc)
    symbol = symbol.upper()
    calendar_code = MARKETS[market].calendar
    params = MARKETS[market].provider_params
    inst = get_or_create_instrument(session, symbol, market)

    overlap = session.execute(
        select(PriceBar.session_date, PriceBar.close)
        .where(PriceBar.instrument_id == inst.id)
        .order_by(PriceBar.session_date.desc())
        .limit(OVERLAP_SESSIONS)
    ).all()
    stored_close = {d: c for d, c in overlap}
    mode = "incremental" if overlap else "full"
    run = IngestionRun(provider=provider.name, symbol=symbol, market=market, mode=mode, started_at=now)

    try:
        start = min(stored_close) if overlap else None
        raw = provider.daily_history(symbol, start, None, 5000, params)
        run.provider = raw.source  # the router's actual pick
        bars, report = validate_daily_bars(raw.rows, calendar_code, now=now)

        # Split-adjusted history changes retroactively after a split; appending would mix price bases.
        drifted = [b.date for b in bars if b.date in stored_close
                   and abs(b.close - stored_close[b.date]) / stored_close[b.date] > MAX_CLOSE_DRIFT]
        if drifted:
            log.warning("%s: stored closes changed on %s, re-fetching full history", symbol, drifted)
            run.mode = "full_refetch"
            raw = provider.daily_history(symbol, None, None, 5000, params)
            bars, report = validate_daily_bars(raw.rows, calendar_code, now=now)
            session.execute(delete(PriceBar).where(PriceBar.instrument_id == inst.id))

        # yields near zero (2020-21) swing by huge ratios: that's real, not a broken price history
        if run.mode != "incremental" and symbol not in MACRO and len(kept := trim_broken_history(bars)) < len(bars):
            log.warning("%s: dropped %d bars before the price jump on %s", symbol, len(bars) - len(kept), kept[0].date)
            bars = kept

        if bars:
            stmt = insert(PriceBar).values([
                {"instrument_id": inst.id, "session_date": b.date, "open": b.open, "high": b.high,
                 "low": b.low, "close": b.close, "volume": b.volume,
                 "source": raw.source, "adjustment": raw.adjustment}
                for b in bars
            ])
            cols = ("open", "high", "low", "close", "volume", "source", "adjustment")
            session.execute(stmt.on_conflict_do_update(
                index_elements=["instrument_id", "session_date"],
                set_={c: stmt.excluded[c] for c in cols} | {"ingested_at": func.now()},
            ))

        inst.exchange, inst.mic_code = raw.exchange, raw.mic_code
        inst.currency, inst.exchange_timezone = raw.currency, raw.exchange_timezone
        run.status = "ok"
        run.rows_received, run.rows_stored, run.rows_rejected = report.rows_received, len(bars), len(report.rejected)
        run.report = report.model_dump(mode="json")
    except ProviderError as exc:
        run.status, run.error = "error", str(exc)[:500]
        if not overlap:  # don't keep an instrument row for a symbol we never got data for
            session.delete(inst)
        finish_run(session, run)
        raise

    finish_run(session, run)
    return run


def finish_run(session: Session, run: IngestionRun) -> None:
    run.finished_at = datetime.now(timezone.utc)
    session.add(run)
    session.commit()
    log.info("ingest %s %s: %s, stored %d, rejected %d",
             run.symbol, run.mode, run.status, run.rows_stored, run.rows_rejected)
