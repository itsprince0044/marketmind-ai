from datetime import date

import httpx
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.main import app, get_provider
from app.providers.base import ProviderError, RawHistory
from app.providers.twelvedata import TwelveDataProvider
from app.services.validation import get_calendar

# 60 synthetic bars on real NYSE sessions ending 2025-06-30 (test data, not real prices)
SESSIONS = get_calendar("XNYS").sessions_in_range("2025-01-01", "2025-06-30")[-60:]
ROWS = [
    {"date": s.date().isoformat(), "open": "100", "high": str(101 + i), "low": "99", "close": str(100 + i), "volume": "5000"}
    for i, s in enumerate(SESSIONS)
]


class FakeProvider:
    name = "fake"

    def __init__(self, error: ProviderError | None = None):
        self.error = error

    def daily_history(self, symbol, start, end, outputsize):
        if self.error:
            raise self.error
        return RawHistory(symbol=symbol, exchange="NASDAQ", mic_code="XNGS", currency="USD",
                          exchange_timezone="America/New_York", source="fake", adjustment="splits", rows=ROWS)


@pytest.fixture
def client():
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_daily_endpoint(client):
    app.dependency_overrides[get_provider] = lambda: FakeProvider()
    resp = client.get("/api/v1/stocks/aapl/daily", params={"end_date": "2025-06-30"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["meta"]["symbol"] == "AAPL"
    assert body["meta"]["data_type"] == "end_of_day"
    assert body["validation"]["rows_accepted"] == 60
    assert body["validation"]["is_stale"] is False
    assert body["latest"]["date"] == "2025-06-30"
    assert body["latest"]["sma_20"] is not None and len(body["bars"]) == 60


def test_provider_error_is_passed_through(client):
    app.dependency_overrides[get_provider] = lambda: FakeProvider(ProviderError("No US daily data", 404))
    assert client.get("/api/v1/stocks/ZZZZ/daily").status_code == 404


def test_invalid_input_rejected(client):
    app.dependency_overrides[get_provider] = lambda: FakeProvider()
    assert client.get("/api/v1/stocks/AA$PL/daily").status_code == 422
    assert client.get("/api/v1/stocks/AAPL/daily", params={"start_date": "2025-02-01", "end_date": "2025-01-01"}).status_code == 422


# --- Twelve Data adapter, with HTTP mocked ---

def mock_provider(payload, captured=None):
    def handler(request: httpx.Request):
        if captured is not None:
            captured.append(request)
        return httpx.Response(200, json=payload)
    return TwelveDataProvider("secret-key", transport=httpx.MockTransport(handler))


def test_twelvedata_parses_response_and_keeps_key_out_of_url():
    payload = {
        "meta": {"symbol": "AAPL", "interval": "1day", "currency": "USD", "exchange_timezone": "America/New_York",
                 "exchange": "NASDAQ", "mic_code": "XNGS", "type": "Common Stock"},
        "values": [{"datetime": "2025-06-30", "open": "1", "high": "2", "low": "0.5", "close": "1.5", "volume": "10"}],
        "status": "ok",
    }
    captured = []
    raw = mock_provider(payload, captured).daily_history("AAPL", date(2025, 6, 1), None, 100)
    assert raw.rows == [{"date": "2025-06-30", "open": "1", "high": "2", "low": "0.5", "close": "1.5", "volume": "10"}]
    assert raw.mic_code == "XNGS"
    req = captured[0]
    assert "secret-key" not in str(req.url)
    assert req.headers["Authorization"] == "apikey secret-key"
    assert req.url.params["start_date"] == "2025-06-01"


@pytest.mark.parametrize("code,status", [(400, 404), (404, 404), (429, 503), (401, 502), (500, 502)])
def test_twelvedata_error_mapping(code, status):
    with pytest.raises(ProviderError) as exc:
        mock_provider({"code": code, "message": "x", "status": "error"}).daily_history("AAPL", None, None, 10)
    assert exc.value.status_code == status


def test_missing_api_key():
    with pytest.raises(ProviderError) as exc:
        TwelveDataProvider("")
    assert exc.value.status_code == 503
