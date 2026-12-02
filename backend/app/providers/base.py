from datetime import date
from typing import Protocol

from pydantic import BaseModel


class RawHistory(BaseModel):
    """Provider output, normalised to our field names but NOT yet validated."""

    symbol: str
    exchange: str | None
    mic_code: str | None
    currency: str | None
    exchange_timezone: str | None
    source: str
    adjustment: str
    # each row: {"date", "open", "high", "low", "close", "volume"}, values as the provider sent them
    rows: list[dict]


class ProviderError(Exception):
    """A provider failure, mapped to an HTTP status the API can return as-is."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


class MarketDataProvider(Protocol):
    name: str

    def daily_history(
        self, symbol: str, start: date | None, end: date | None, outputsize: int, market_params: dict | None = None
    ) -> RawHistory: ...
