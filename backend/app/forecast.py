"""Forecasting command line. Typical daily routine, after the US close:

    python -m app.ingest --universe universe/us_core.txt    # prices
    python -m app.forecast score                            # grade yesterday's forecasts
    python -m app.forecast predict                          # forecast the next session

    python -m app.forecast backtest                         # walk-forward evaluation (run occasionally)
    python -m app.forecast factors                          # does each factor group help? (after a backtest)

    python -m app.forecast nightly      # all of the above except backtest, for every market that is due.
                                        # Safe to run hourly: scripts/install_nightly.sh schedules it.
"""

import argparse
import json
import logging
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
from sqlalchemy import select

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine, init_db
from app.markets import MACRO, MARKETS
from app.forecasting.service import factor_study, predict_next, run_backtest, score_predictions
from app.ingest import read_universe
from app.models import Instrument, Prediction
from app.providers.base import ProviderError
from app.providers.yahoo import market_provider
from app.services.ingestion import ingest_symbol
from app.services.validation import CalendarCoverageError, get_calendar, last_completed_session
from app.studies import fundamentals as fu

log = logging.getLogger(__name__)
SETTLE = timedelta(hours=1)  # wait after the close so the provider's final (post-auction) bar is published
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
            failed = []
            for i, symbol in enumerate(symbols):
                time.sleep(delay if i else 0)
                try:
                    ingest_symbol(session, provider, symbol, market)
                except ProviderError as exc:
                    failed.append(symbol)
                    log.warning("%s %s: %s", market, symbol, exc)
            scored = score_predictions(session)
            if market == "US" and get_settings().sec_user_agent:  # the model reads company filings from disk
                try:
                    log.info("US filings: %s", fu.fetch_all(get_settings().sec_user_agent, refresh_days=6))
                except (ProviderError, OSError, ValueError) as exc:  # old filings beat no forecast
                    log.warning("US filings refresh failed, using stored ones: %s", exc)
            made = predict_next(session, datetime.now(timezone.utc), market)
            log.info("%s: ingested %d/%d, scored %d, stored %d forecasts%s", market, len(symbols) - len(failed),
                     len(symbols), scored, len(made), "" if made else " (no current data yet: retried next run)")
        except (ValueError, CalendarCoverageError) as exc:  # too late, or calendar ran out: say so, keep going
            log.error("%s: %s", market, exc)
            failures += 1
            session.rollback()
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description="MarketMind forecasting")
    parser.add_argument("command", choices=["backtest", "factors", "predict", "score", "nightly"])
    parser.add_argument("--market", choices=list(MARKETS), default="US")
    args = parser.parse_args()
    logging.basicConfig(level=get_settings().log_level, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request drowns the nightly log
    init_db()
    with Session(get_engine()) as session:
        try:
            if args.command == "backtest":
                for version, m in run_backtest(session, args.market).items():
                    print(version, json.dumps(m["overall"]), "\n  ->", m["verdict"]["reason"])
            elif args.command == "factors":
                for h, res in factor_study(session, args.market)["horizons"].items():
                    for group, r in res.items():
                        print(h, group, json.dumps(r))
            elif args.command == "nightly":
                return 1 if nightly(session, datetime.now(timezone.utc)) else 0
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
