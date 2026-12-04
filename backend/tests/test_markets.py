from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.db import get_session
from app.forecasting.dataset import load_dataset
from app.main import app, get_provider
from app.markets import MARKETS
from app.services.ingestion import ingest_symbol
from app.services.scanner import scan
from app.services.validation import CalendarCoverageError, get_calendar, last_completed_session, validate_daily_bars
from conftest import FakeProvider, make_rows
from test_api import mock_provider

# Real exchange sessions; prices are SYNTHETIC
LONDON = [s.date() for s in get_calendar("XLON").sessions_in_range("2024-01-02", "2025-06-30")]
AFTER_LONDON_CLOSE = datetime(2025, 6, 30, 20, 0, tzinfo=timezone.utc)
INDIA_AFTER_CALENDAR = datetime(2027, 1, 5, 12, 0, tzinfo=timezone.utc)  # XBOM data ends 2026-12-31


def rows(n=len(LONDON), sessions=LONDON, start=100.0):
    return make_rows([start + i * 0.05 for i in range(n)], sessions=sessions)


@pytest.fixture
def client(db):
    app.dependency_overrides[get_session] = lambda: db
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_registry_is_consistent():
    for m in MARKETS.values():
        assert get_calendar(m.calendar).tz is not None and m.index_proxy and m.provider_params
    assert MARKETS["UK"].provider_params == {"yahoo_suffix": ".L"}


def test_uk_ingestion_uses_london_calendar_and_listing(db):
    data = rows()
    data.append({**data[-1], "date": "2025-08-25"})  # UK Summer bank holiday (US markets were open)
    provider = FakeProvider({"BARC": data})
    run = ingest_symbol(db, provider, "BARC", "UK", now=datetime(2025, 8, 26, 20, tzinfo=timezone.utc))
    assert provider.market_params == {"yahoo_suffix": ".L"}
    assert run.report["calendar"] == "XLON"
    assert run.report["rejected"] == [{"date": "2025-08-25", "issue": "not a XLON trading session"}]
    july_4 = date(2025, 7, 4)  # US holiday, normal London session
    assert get_calendar("XLON").is_session(str(july_4)) and not get_calendar("XNYS").is_session(str(july_4))


def test_same_ticker_in_two_markets_stays_separate(client):
    provider = FakeProvider({"BP": rows()})
    app.dependency_overrides[get_provider] = lambda: provider
    client.get("/api/v1/stocks/BP/daily", params={"market": "UK"})
    provider.data["BP"] = make_rows([30.0] * 300)  # a different price series for the US listing
    client.get("/api/v1/stocks/BP/daily", params={"market": "US"})

    uk = client.get("/api/v1/stocks/BP/daily", params={"market": "UK", "refresh": False}).json()
    us = client.get("/api/v1/stocks/BP/daily", params={"market": "US", "refresh": False}).json()
    assert uk["validation"]["calendar"] == "XLON" and us["validation"]["calendar"] == "XNYS"
    assert uk["latest"]["close"] != us["latest"]["close"]
    hits = client.get("/api/v1/stocks", params={"q": "BP"}).json()
    assert {h["market"] for h in hits} == {"UK", "US"}
    assert [h["market"] for h in client.get("/api/v1/stocks", params={"q": "BP", "market": "UK"}).json()] == ["UK"]


def test_twelvedata_selects_listing_by_mic_code():
    payload = {"meta": {"symbol": "BARC", "currency": "GBp", "exchange_timezone": "Europe/London",
                        "exchange": "LSE", "mic_code": "XLON"}, "values": [], "status": "ok"}
    captured = []
    raw = mock_provider(payload, captured).daily_history("BARC", None, None, 10, {"mic_code": "XLON"})
    assert captured[0].url.params["mic_code"] == "XLON" and "country" not in captured[0].url.params
    assert raw.currency == "GBp"  # pence: stored as the provider reports it, never converted silently


def test_india_past_calendar_end_is_flagged_not_guessed():
    with pytest.raises(CalendarCoverageError, match="2026-12-31"):
        last_completed_session("XBOM", INDIA_AFTER_CALENDAR)
    sessions = [s.date() for s in get_calendar("XBOM").sessions_in_range("2026-12-01", "2026-12-31")]
    data = rows(len(sessions), sessions) + [{**rows(1, sessions)[0], "date": "2027-01-04"}]
    bars, report = validate_daily_bars(data, "XBOM", now=INDIA_AFTER_CALENDAR)
    assert bars[-1].date == date(2026, 12, 31) and report.is_stale and "2026-12-31" in report.calendar_warning
    assert report.rejected[0].date == "2027-01-04" and "can't verify" in report.rejected[0].issue


def test_scanner_reports_calendar_gap(db):
    sessions = [s.date() for s in get_calendar("XBOM").sessions_in_range("2025-06-01", "2026-12-31")]
    ingest_symbol(db, FakeProvider({"TCS": rows(len(sessions), sessions)}), "TCS", "IN",
                  now=datetime(2026, 12, 31, 12, tzinfo=timezone.utc))
    out = scan(db, INDIA_AFTER_CALENDAR, "IN")
    assert out["results"] == [] and out["stale_symbols"] == ["TCS"] and "XBOM" in out["calendar_warning"]
    assert scan(db, INDIA_AFTER_CALENDAR, "IN", include_stale=True)["results"][0]["symbol"] == "TCS"


def test_market_endpoints(client):
    body = client.get("/api/v1/markets").json()
    assert [m["code"] for m in body["supported"]] == ["US", "UK", "IN"] and set(body["unsupported"]) == {"PH", "VN", "NP"}
    uk = client.get("/api/v1/market/status", params={"market": "UK"}).json()
    assert uk["exchange_timezone"] == "Europe/London" and uk["index_proxy"] == "ISF" and "is_open" in uk
    assert client.get("/api/v1/market/status", params={"market": "VN"}).status_code == 422
    news = client.get("/api/v1/stocks/BP/news", params={"market": "UK"}).json()
    assert news["items"] == [] and "US-listed companies only" in news["unavailable"]


def test_forecast_features_use_the_markets_own_index(db):
    provider = FakeProvider({"BARC": rows(), "ISF": rows(start=50.0), "SPY": rows(start=500.0)})
    for s in ("BARC", "ISF"):
        ingest_symbol(db, provider, s, "UK", now=AFTER_LONDON_CLOSE)
    data = load_dataset(db, "UK")
    assert set(data["symbol"]) == {"BARC", "ISF"} and data["mkt_ret_5d"].notna().any()
    assert load_dataset(db, "US").empty  # markets never mix


def test_yahoo_provider_parses_chart_and_routes_by_market():
    import httpx
    from app.providers.yahoo import MarketRouter, YahooProvider
    seen = []
    chart = {"chart": {"result": [{
        "meta": {"currency": "INR", "fullExchangeName": "NSE", "exchangeTimezoneName": "Asia/Kolkata"},
        "timestamp": [1764646200, 1764732600, 1764819000],  # 2025-12-02/03/04 09:15 IST
        "indicators": {"quote": [{"open": [1, None, 3], "high": [1, None, 3], "low": [1, None, 3],
                                  "close": [1, None, 3], "volume": [10, None, 30]}]}}], "error": None}}

    def handler(req):
        seen.append(req.url)
        return httpx.Response(200, json=chart)
    yahoo = YahooProvider(transport=httpx.MockTransport(handler))
    raw = yahoo.daily_history("BT.A", None, None, 10, {"yahoo_suffix": ".NS"})
    assert seen[0].path.endswith("/BT-A.NS") and raw.symbol == "BT.A" and raw.source == "yahoo"
    assert [r["date"] for r in raw.rows] == ["2025-12-02", "2025-12-04"]  # null (halt) rows skipped, local dates

    class Td:
        def daily_history(self, *a):
            return "twelvedata"
    router = MarketRouter(Td(), yahoo)
    assert router.daily_history("AAPL", None, None, 5, {"country": "United States"}) == "twelvedata"
    assert router.daily_history("X", None, None, 5, {"yahoo_suffix": ".L"}).source == "yahoo"
    assert MarketRouter(None, yahoo).daily_history("AAPL", None, None, 5, {"country": "United States"}).source == "yahoo"


def test_yahoo_unknown_symbol_is_404():
    import httpx
    from app.providers.base import ProviderError
    from app.providers.yahoo import YahooProvider
    body = {"chart": {"result": None, "error": {"code": "Not Found"}}}
    yahoo = YahooProvider(transport=httpx.MockTransport(lambda r: httpx.Response(404, json=body)))
    with pytest.raises(ProviderError) as exc:
        yahoo.daily_history("NOPE", None, None, 5, {"yahoo_suffix": ".L"})
    assert exc.value.status_code == 404


def test_yahoo_pence_converted_to_pounds():
    import httpx
    from app.providers.yahoo import YahooProvider
    chart = {"chart": {"result": [{
        "meta": {"currency": "GBp", "exchangeTimezoneName": "Europe/London"},
        "timestamp": [1764666000],  # 2025-12-02 09:00 London
        "indicators": {"quote": [{"open": [1000], "high": [1050], "low": [990], "close": [1020],
                                  "volume": [500]}]}}], "error": None}}
    yahoo = YahooProvider(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=chart)))
    raw = yahoo.daily_history("LSEG", None, None, 5, {"yahoo_suffix": ".L"})
    assert raw.currency == "GBP" and raw.rows[0]["close"] == 10.2 and raw.rows[0]["volume"] == 500
