"""Refresh the earnings / dividend calendar for every market.

    python -m app.feeds                 # only if older than 12 h
    python -m app.feeds --force         # everything
    python -m app.feeds --market UK

Scheduled hourly next to the nightly forecasts by scripts/install_nightly.sh.
"""

import argparse
import logging
import sys
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine, init_db
from app.markets import MARKETS
from app.providers.feeds import Feeds
from app.services.feeds import CALENDAR_TTL, is_stale, refresh_calendar

log = logging.getLogger(__name__)


def refresh_all(session: Session, feeds: Feeds, markets: list[str], force: bool = False) -> int:
    """Returns the number of feeds that failed."""
    failed = 0
    for market in markets:
        now = datetime.now(timezone.utc)
        if force or is_stale(session, market, "_calendar", "calendar", now, CALENDAR_TTL):
            res = refresh_calendar(session, feeds, market, now)
            failed += len(res["failed"])
            log.info("%s: calendar %d events stored, %d failures", market, res["stored"], len(res["failed"]))
    return failed


def main() -> int:
    parser = argparse.ArgumentParser(description="Refresh the earnings / dividend calendar")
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
