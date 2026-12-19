from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient

from app.db import get_session
from app.main import app, get_provider
from app.providers.base import ProviderError
from app.providers.twelvedata import TwelveDataProvider
from conftest import FakeProvider, make_rows

ROWS = make_rows([100.0 + i * 0.5 for i in range(300)])  # synthetic, ends 2025-06-30


@pytest.fixture
def client(db):
    app.dependency_overrides[get_session] = lambda: db
    yield TestClient(app)
    app.dependency_overrides.clear()


def use_provider(provider):
    app.dependency_overrides[get_provider] = lambda: provider
    return provider


def test_daily_fetches_stores_then_serves(client):
    provider = use_provider(FakeProvider({"AAPL": ROWS}))
    resp = client.get("/api/v1/stocks/aapl/daily", params={"outputsize": 50})
    assert resp.status_code == 200
    body = resp.json()
    assert len(provider.calls) == 1
    assert body["meta"]["symbol"] == "AAPL" and body["meta"]["source"] == "fake"
    assert body["meta"]["last_ingestion"]["status"] == "ok"
    assert body["validation"]["rows_accepted"] == 300
    # synthetic data ends mid-2025, so against today's date it is correctly flagged stale
    assert body["validation"]["is_stale"] is True
    assert len(body["bars"]) == 50 and body["latest"]["date"] == "2025-06-30"
    assert body["bars"][0]["sma_200"] is not None  # indicators computed on full history before slicing


def test_daily_date_range(client):
    use_provider(FakeProvider({"AAPL": ROWS}))
    body = client.get("/api/v1/stocks/AAPL/daily",
                      params={"start_date": "2025-06-02", "end_date": "2025-06-06"}).json()
    assert [b["date"] for b in body["bars"]] == ["2025-06-02", "2025-06-03", "2025-06-04", "2025-06-05", "2025-06-06"]


def test_daily_serves_stored_data_when_provider_fails(client):
    use_provider(FakeProvider({"AAPL": ROWS}))
    client.get("/api/v1/stocks/AAPL/daily")
    use_provider(FakeProvider(error=ProviderError("Provider rate limit reached", 503)))
    body = client.get("/api/v1/stocks/AAPL/daily").json()
    assert body["meta"]["refresh_error"] == "Provider rate limit reached"
    assert body["validation"]["is_stale"] is True and body["latest"] is not None


def test_daily_errors(client):
    use_provider(FakeProvider({}))
    assert client.get("/api/v1/stocks/ZZZZ/daily").status_code == 404
    use_provider(None)
    resp = client.get("/api/v1/stocks/AAPL/daily")
    assert resp.status_code == 503 and "API_KEY" in resp.json()["detail"]
    assert client.get("/api/v1/stocks/AA$PL/daily").status_code == 422
    assert client.get("/api/v1/stocks/AAPL/daily",
                      params={"start_date": "2025-02-01", "end_date": "2025-01-01"}).status_code == 422


def test_scanner_endpoint(client):
    use_provider(FakeProvider({"AAPL": ROWS}))
    client.get("/api/v1/stocks/AAPL/daily")
    body = client.get("/api/v1/scanner", params={"signal": "gainers"}).json()
    assert body["stale_symbols"] == ["AAPL"] and body["results"] == []  # synthetic data is old
    body = client.get("/api/v1/scanner", params={"signal": "gainers", "include_stale": True, "min_price": 1}).json()
    assert body["results"][0]["symbol"] == "AAPL" and body["data_type"] == "end_of_day"
    assert client.get("/api/v1/scanner", params={"signal": "nope"}).status_code == 422
    assert client.get("/api/v1/scanner", params={"sort": "nope"}).status_code == 422


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "database": "ok"}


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


def test_refresh_false_never_calls_provider(client):
    provider = use_provider(FakeProvider({"AAPL": ROWS}))
    assert client.get("/api/v1/stocks/AAPL/daily", params={"refresh": False}).status_code == 404
    assert provider.calls == []
    client.get("/api/v1/stocks/AAPL/daily")
    body = client.get("/api/v1/stocks/AAPL/daily", params={"refresh": False}).json()
    assert len(provider.calls) == 1 and body["latest"]["date"] == "2025-06-30"


def test_search(client):
    use_provider(FakeProvider({"AAPL": ROWS, "AMZN": ROWS, "MSFT": ROWS}))
    for s in ("AAPL", "AMZN", "MSFT"):
        client.get(f"/api/v1/stocks/{s}/daily")
    body = client.get("/api/v1/stocks", params={"q": "a"}).json()
    assert [(h["symbol"], h["latest_session"]) for h in body] == [("AAPL", "2025-06-30"), ("AMZN", "2025-06-30")]
    assert body[0]["name"] == "Apple Inc."
    # company names find tickers too, any case, and an exact ticker comes first
    assert [h["symbol"] for h in client.get("/api/v1/stocks", params={"q": "microSOFT"}).json()] == ["MSFT"]
    assert client.get("/api/v1/stocks", params={"q": "Zzzz Corp"}).json() == []
    assert client.get("/api/v1/stocks", params={"q": "A%"}).status_code == 422


def test_market_status(client):
    body = client.get("/api/v1/market/status").json()
    assert body["exchange_timezone"] == "America/New_York"
    assert isinstance(body["is_open"], bool)
    assert body["next_open"] and body["next_close"] and body["last_completed_session"]


def test_scanner_signals(client):
    body = client.get("/api/v1/scanner/signals").json()
    assert "unusual_volume" in body and "buyers or sellers" in body["unusual_volume"]
