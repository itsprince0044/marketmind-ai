import logging
from datetime import date, datetime, timezone
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Path, Query

from app.config import get_settings
from app.db import check_database
from app.providers.base import MarketDataProvider, ProviderError
from app.providers.twelvedata import TwelveDataProvider
from app.services.indicators import compute_indicators
from app.services.validation import validate_daily_bars

logging.basicConfig(level=get_settings().log_level)

app = FastAPI(
    title="MarketMind AI",
    version="0.1.0",
    description="Phase 1: validated US daily price history with basic indicators.",
)

DISCLAIMER = "Historical market data for research only. Not investment advice."


def get_provider() -> MarketDataProvider:
    try:
        return TwelveDataProvider(get_settings().twelvedata_api_key)
    except ProviderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "database": check_database()}


@app.get("/api/v1/stocks/{symbol}/daily")
def daily_history(
    symbol: Annotated[str, Path(pattern=r"^[A-Za-z0-9.\-]{1,10}$", description="US ticker, e.g. AAPL")],
    provider: Annotated[MarketDataProvider, Depends(get_provider)],
    start_date: date | None = None,
    end_date: date | None = None,
    outputsize: Annotated[int, Query(ge=1, le=5000)] = 300,
) -> dict:
    """Daily OHLCV for one US stock, validated against the NYSE calendar, with indicators per bar."""
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=422, detail="start_date must be on or before end_date")

    try:
        raw = provider.daily_history(symbol.upper(), start_date, end_date, outputsize)
    except ProviderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))

    bars, report = validate_daily_bars(raw.rows, calendar_code="XNYS", end=end_date)
    rows = compute_indicators(bars)

    return {
        "meta": {
            "symbol": raw.symbol,
            "exchange": raw.exchange,
            "mic_code": raw.mic_code,
            "currency": raw.currency,
            "exchange_timezone": raw.exchange_timezone,
            "source": raw.source,
            "data_type": "end_of_day",
            "price_adjustment": raw.adjustment,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "disclaimer": DISCLAIMER,
        },
        "validation": report.model_dump(mode="json"),
        "latest": rows[-1] if rows else None,
        "bars": rows,
    }
