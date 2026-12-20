"""Command line ingestion.

    python -m app.ingest AAPL MSFT
    python -m app.ingest --universe universe/us_core.txt
    python -m app.ingest --market UK --universe universe/uk_core.txt
"""

import argparse
import logging
import sys
import time
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import get_settings
from app.markets import MARKETS
from app.db import get_engine, init_db
from app.providers.base import ProviderError
from app.providers.yahoo import market_provider
from app.services.ingestion import ingest_symbol


def read_universe(path: Path) -> list[str]:
    """One symbol per line; '#' starts a comment."""
    return [s for line in path.read_text().splitlines() if (s := line.split("#")[0].strip())]


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest daily bars into the database")
    parser.add_argument("symbols", nargs="*")
    parser.add_argument("--universe", type=Path, help="text file, one symbol per line, # for comments")
    parser.add_argument("--delay", type=float, default=8.0, help="seconds between requests (free tier: 8/min)")
    parser.add_argument("--market", choices=list(MARKETS), default="US")
    args = parser.parse_args()
    logging.basicConfig(level=get_settings().log_level, format="%(levelname)s %(message)s")

    symbols = list(args.symbols) + (read_universe(args.universe) if args.universe else [])
    if not symbols:
        parser.error("give symbols or --universe")

    try:
        provider = market_provider(get_settings().twelvedata_api_key)
        if provider.twelvedata is None or args.market != "US":
            args.delay = min(args.delay, 1.0)  # Yahoo has no 8/min cap
    except ProviderError as exc:
        print(exc, file=sys.stderr)
        return 1

    init_db()
    failed = []
    with Session(get_engine()) as session:
        for i, symbol in enumerate(symbols):
            if i:
                time.sleep(args.delay)
            try:
                ingest_symbol(session, provider, symbol, args.market)
            except ProviderError as exc:
                failed.append(f"{symbol}: {exc}")
    print(f"done: {len(symbols) - len(failed)} ok, {len(failed)} failed")
    for f in failed:
        print("  " + f)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
