"""Forecasting command line. Typical daily routine, after the US close:

    python -m app.ingest --universe universe/us_core.txt    # prices
    python -m app.forecast score                            # grade yesterday's forecasts
    python -m app.forecast predict                          # forecast the next session

    python -m app.forecast backtest                         # walk-forward evaluation (run occasionally)
    python -m app.forecast factors                          # does each factor group help? (after a backtest)

    python -m app.forecast nightly      # all of the above except backtest, for every market that is due.
                                        # Safe to run hourly: scripts/install_nightly.sh schedules it.
    python -m app.forecast opening      # US calm/wild forecast again just after the open (run every few minutes)
"""

import argparse
import json
import logging
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
from sqlalchemy import func, select

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine, init_db
from app.markets import MACRO, MARKETS
from app.forecasting.dataset import HORIZONS
from app.forecasting.service import factor_study, predict_next, predict_open, run_backtest, score_predictions
from app.ingest import read_universe
from app.models import Instrument, Prediction, PriceBar
from app.providers.base import ProviderError
from app.providers.sec_edgar import SecEdgarProvider
from app.providers.yahoo import YahooProvider, market_provider
from app.services.feeds import refresh_results
from app.services.ingestion import ingest_symbol
from app.services.validation import CalendarCoverageError, get_calendar, last_completed_session
from app.studies import fundamentals as fu

log = logging.getLogger(__name__)
SETTLE = timedelta(hours=1)
OPENING = (timedelta(minutes=5), timedelta(minutes=60))  # the after-open forecast is made in this window after the open  # wait after the close so the provider's final (post-auction) bar is published
UNIVERSE = Path(__file__).resolve().parent.parent / "universe"


def nightly_due(session: Session, market: str, now: datetime) -> str | None:
    """None if `market` needs its nightly run now, otherwise why not."""
    cal = get_calendar(MARKETS[market].calendar)
    as_of = last_completed_session(MARKETS[market].calendar, now)
    if as_of is None:
        return "no completed session yet"
    if now < cal.session_close(pd.Timestamp(as_of)) + SETTLE:
        return f"{as_of} closed less than {SETTLE} ago"
    if now >= cal.session_open(cal.next_session(pd.Timestamp(as_of))):
        return "next session already open: wait for its close"
    # shortcut: "done" = any forecast for this session; symbols still stale at that point are not retried
    done = session.scalar(select(Prediction.id).join(Instrument).where(
        Instrument.market == market, Prediction.as_of_session == as_of).limit(1))
    return f"forecasts for {as_of} already made" if done else None


# seconds to wait before each retry of the stocks that failed; the long ones are for Yahoo, which most nights
# answers without the newest day for ~2 hours (01:00-02:45 UTC)
RETRIES = (60, 300, 1800, 3600, 3600)


def behind(session: Session, run) -> bool:
    """The download worked but has no price yet for the last finished session. A stock with nothing for over a
    week (no longer traded) is not behind: retrying it would only hold up the night."""
    report = getattr(run, "report", None) or {}
    if not report.get("is_stale") or not report.get("last_completed_session"):
        return False
    newest = session.scalar(select(func.max(PriceBar.session_date)).join(Instrument)
                            .where(Instrument.symbol == run.symbol, Instrument.market == run.market))
    return newest is not None and newest >= date.fromisoformat(report["last_completed_session"]) - timedelta(days=7)


def ingest_all(session: Session, provider, symbols: list[str], market: str, delay: float) -> list[str]:
    """Bring every symbol's prices up to date; returns the ones that still failed after the retries.
    Failures come in bursts (e.g. the Mac just woke and the network isn't back yet), so retry after a wait.
    A download without the newest day counts as failed too."""
    todo = symbols
    for wait in (0, *RETRIES):
        if not todo:
            break
        if wait:
            log.info("%s: retrying %d stocks in %d s", market, len(todo), wait)
            time.sleep(wait)
        failed = []
        for i, symbol in enumerate(todo):
            time.sleep(delay if i else 0)
            try:
                run = ingest_symbol(session, provider, symbol, market)
                if run.status != "ok" or behind(session, run):
                    failed.append(symbol)
            except ProviderError as exc:
                failed.append(symbol)
                log.warning("%s %s: %s", market, symbol, exc)
        todo = failed
    return todo


def nightly(session: Session, now: datetime) -> int:
    """Prices -> score -> predict for each market that is due. Returns how many markets failed."""
    failures = 0
    provider = market_provider(get_settings().twelvedata_api_key)
    for market in MARKETS:
        try:
            if reason := nightly_due(session, market, now):
                log.info("%s: skip (%s)", market, reason)
                continue
            # every stock already stored (e.g. a loaded S&P 500), plus the core list for a fresh database
            stored = session.scalars(select(Instrument.symbol).where(Instrument.market == market)).all()
            symbols = sorted(set(stored) | set(read_universe(UNIVERSE / f"{market.lower()}_core.txt"))
                             | (set(MACRO) if market == "US" else set()))  # VIX and yields: model inputs
            delay = 8.0 if market == "US" and provider.twelvedata else 1.0  # Twelve Data free tier: 8/min
            failed = ingest_all(session, provider, symbols, market, delay)
            scored = score_predictions(session)
            if market == "US" and get_settings().sec_user_agent:  # the model reads company filings from disk
                try:
                    log.info("US filings: %s", fu.fetch_all(get_settings().sec_user_agent, refresh_days=6))
                except (ProviderError, OSError, ValueError) as exc:  # old filings beat no forecast
                    log.warning("US filings refresh failed, using stored ones: %s", exc)
            results(session, market)  # tonight's after-the-close reports, before the forecast
            made = predict_next(session, datetime.now(timezone.utc), market)
            log.info("%s: ingested %d/%d, scored %d, stored %d forecasts%s", market, len(symbols) - len(failed),
                     len(symbols), scored, len(made), "" if made else " (no current data yet: retried next run)")
        except (ValueError, CalendarCoverageError) as exc:  # too late, or calendar ran out: say so, keep going
            log.error("%s: %s", market, exc)
            failures += 1
            session.rollback()
    return failures


def results(session: Session, market: str) -> None:
    """Refresh when results reports came out (US, SEC). A failure leaves the stored ones: old dates beat no forecast."""
    if market != "US" or not get_settings().sec_user_agent:
        return
    try:
        log.info("US results dates: %s", {k: (v if k == "stored" else len(v)) for k, v in
                                          refresh_results(session, SecEdgarProvider(get_settings().sec_user_agent)).items()})
    except ProviderError as exc:
        session.rollback()
        log.warning("US results dates refresh failed, using stored ones: %s", exc)


def opening_due(session: Session, now: datetime, market: str = "US") -> str | None:
    """None if the after-open calm/wild forecast should be made now, otherwise why not."""
    cal = get_calendar(MARKETS[market].calendar)
    today = pd.Timestamp(now.astimezone(cal.tz).date())
    if not cal.is_session(today):
        return "no session today"
    since = now - cal.session_open(today)
    if not OPENING[0] <= since <= OPENING[1]:
        return "outside the after-open window"
    made = session.scalar(select(Prediction.id).join(Instrument).where(
        Instrument.market == market, Prediction.horizon == "mvo", Prediction.target_session == today.date()).limit(1))
    return "already made today" if made else None


def opening(session: Session, now: datetime, provider=None, market: str = "US") -> int:
    """Read today's opening prices and make the after-open calm/wild forecast. Returns how many were stored."""
    if reason := opening_due(session, now, market):
        log.debug("opening: skip (%s)", reason)
        return 0
    results(session, market)  # reports filed before this morning's open
    provider = provider or YahooProvider()  # one request per stock; Twelve Data's free tier is too slow for this
    today = now.astimezone(get_calendar(MARKETS[market].calendar).tz).date()
    opens = {}
    for symbol in session.scalars(select(Instrument.symbol).where(Instrument.market == market)).all():
        if symbol in MACRO:
            continue
        try:
            bars = provider.daily_history(symbol, today, today, 1, MARKETS[market].provider_params).rows
        except ProviderError:
            continue
        if bars and bars[-1]["date"] == today.isoformat() and bars[-1].get("open"):
            opens[symbol] = float(bars[-1]["open"])
        time.sleep(0.2)
    made = predict_open(session, datetime.now(timezone.utc), opens, market)
    log.info("opening: %d opening prices, stored %d forecasts", len(opens), len(made))
    return len(made)


def main() -> int:
    parser = argparse.ArgumentParser(description="MarketMind forecasting")
    parser.add_argument("command", choices=["backtest", "factors", "predict", "score", "nightly", "opening"])
    parser.add_argument("--market", choices=list(MARKETS), default="US")
    parser.add_argument("--horizon", choices=list(HORIZONS), help="backtest only this forecast type")
    args = parser.parse_args()
    logging.basicConfig(level=get_settings().log_level, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request drowns the nightly log
    init_db()
    with Session(get_engine()) as session:
        try:
            if args.command == "backtest":
                for version, m in run_backtest(session, args.market, horizons=args.horizon and [args.horizon]).items():
                    print(version, json.dumps(m["overall"]), "\n  ->", m["verdict"]["reason"])
            elif args.command == "factors":
                for h, res in factor_study(session, args.market)["horizons"].items():
                    for group, r in res.items():
                        print(h, group, json.dumps(r))
            elif args.command == "nightly":
                return 1 if nightly(session, datetime.now(timezone.utc)) else 0
            elif args.command == "opening":
                opening(session, datetime.now(timezone.utc))
            elif args.command == "predict":
                preds = predict_next(session, datetime.now(timezone.utc), args.market)
                print(f"stored {len(preds)} forecasts")
            else:
                print(f"scored {score_predictions(session)} forecasts")
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
