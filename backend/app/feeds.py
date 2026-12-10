"""Refresh headlines and the earnings / dividend calendar for every market.

    python -m app.feeds                 # stale feeds only (market news 15 min, stock news 2 h, calendar 12 h)
    python -m app.feeds --force         # everything
    python -m app.feeds --market UK

Scheduled hourly next to the nightly forecasts by scripts/install_nightly.sh.
"""

import argparse
import logging
import sys
import time
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine, init_db
from app.markets import MARKETS
from app.models import Instrument
from app.providers.base import ProviderError
from app.providers.feeds import Feeds
from app.services.feeds import (CALENDAR_TTL, NEWS_TTL, PAUSE, STOCK_NEWS_TTL, fill_images, is_stale,
                                refresh_calendar, refresh_headlines)

log = logging.getLogger(__name__)


def refresh_all(session: Session, feeds: Feeds, markets: list[str], force: bool = False) -> int:
    """Returns the number of feeds that failed."""
    failed = 0
    for market in markets:
        now = datetime.now(timezone.utc)
        symbols = [""] + sorted(session.scalars(select(Instrument.symbol).where(Instrument.market == market)))
        new = 0
        for symbol in symbols:
            ttl = STOCK_NEWS_TTL if symbol else NEWS_TTL  # a stock page still refreshes its own feed after 15 min
            if force or is_stale(session, market, symbol or "_market", "headlines", now, ttl):
                time.sleep(PAUSE)
                try:
                    new += refresh_headlines(session, feeds, market, now, symbol)
                except ProviderError as exc:
                    failed += 1
                    log.warning("%s %s headlines: %s", market, symbol or "market", exc)
        log.info("%s: %d new headlines, %d pictures found", market, new, fill_images(session, feeds, market, now))
        if force or is_stale(session, market, "_calendar", "calendar", now, CALENDAR_TTL):
            res = refresh_calendar(session, feeds, market, now)
            failed += len(res["failed"])
            log.info("%s: calendar %d events stored, %d failures", market, res["stored"], len(res["failed"]))
    return failed


def main() -> int:
    parser = argparse.ArgumentParser(description="Refresh headlines and the earnings / dividend calendar")
    parser.add_argument("--market", choices=list(MARKETS))
    parser.add_argument("--force", action="store_true", help="ignore freshness and refetch everything")
    args = parser.parse_args()
    logging.basicConfig(level=get_settings().log_level, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    init_db()
    with Session(get_engine()) as session:
        failed = refresh_all(session, Feeds(), [args.market] if args.market else list(MARKETS), args.force)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
