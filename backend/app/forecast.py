"""Forecasting command line. Typical daily routine, after the US close:

    python -m app.ingest --universe universe/us_core.txt    # prices
    python -m app.forecast score                            # grade yesterday's forecasts
    python -m app.forecast predict                          # forecast the next session

    python -m app.forecast backtest                         # walk-forward evaluation (run occasionally)
"""

import argparse
import json
import logging
import sys
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine, init_db
from app.markets import MARKETS
from app.forecasting.service import predict_next, run_backtest, score_predictions


def main() -> int:
    parser = argparse.ArgumentParser(description="MarketMind forecasting")
    parser.add_argument("command", choices=["backtest", "predict", "score"])
    parser.add_argument("--market", choices=list(MARKETS), default="US")
    args = parser.parse_args()
    logging.basicConfig(level=get_settings().log_level, format="%(levelname)s %(message)s")
    init_db()
    with Session(get_engine()) as session:
        try:
            if args.command == "backtest":
                for version, m in run_backtest(session, args.market).items():
                    print(version, json.dumps(m["overall"]), "\n  ->", m["verdict"]["reason"])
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
