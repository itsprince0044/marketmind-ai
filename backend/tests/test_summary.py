from fastapi.testclient import TestClient

from app.db import get_session
from app.main import app
from app.services.ingestion import ingest_symbol
from app.services.summary import headline, market_summary
from conftest import AFTER_LAST_CLOSE, FakeProvider, make_rows

N = 300


def series(last_change: float, start=100.0, last_volume=1_000_000):
    closes = [start] * (N - 1) + [start * (1 + last_change / 100)]
    return make_rows(closes, [1_000_000] * (N - 1) + [last_volume])


def test_summary_counts_breadth_and_value_flow(db):
    # 2 small risers on light volume, 1 big faller on heavy volume: a "mixed day"
    data = {"AAA": series(1.0), "BBB": series(2.0), "CCC": series(-3.0, last_volume=10_000_000),
            "SPY": series(-0.5, start=500.0)}
    provider = FakeProvider(data)
    for s in data:
        ingest_symbol(db, provider, s, "US", now=AFTER_LAST_CLOSE)

    out = market_summary(db, AFTER_LAST_CLOSE, "US")
    assert out["stocks"] == 3  # index ETF excluded from breadth
    assert out["breadth"] == {"advancers": 2, "decliners": 1, "unchanged": 0}
    assert out["value_flow"]["rising_share"] < 0.5
    assert out["headline"].startswith("Mixed day: 2 of 3 stocks rose, but more money traded in falling stocks, led by CCC")
    assert [g["symbol"] for g in out["gainers"]] == ["BBB", "AAA"] and [x["symbol"] for x in out["losers"]] == ["CCC"]
    assert out["indexes"][0]["symbol"] == "SPY" and out["indexes"][0]["is_current"]
    assert out["attention"][0]["symbol"] == "CCC"  # 10x its usual volume
    assert out["outlook"] is None  # no forecasts stored: nothing invented


def test_headline_rules():
    assert headline(0, 0, None, None) == "No price changes to summarise."
    assert headline(8, 2, 0.8, None) == "Broad gains: 8 of 10 stocks rose."
    assert headline(4, 6, 0.3, None) == "Most stocks fell: 6 of 10."
    assert headline(3, 7, 0.6, {"symbol": "X", "change_pct": 4.0}).startswith("Mixed day: 7 of 10 stocks fell")


def test_summary_endpoint_empty_market(db):
    app.dependency_overrides[get_session] = lambda: db
    try:
        body = TestClient(app).get("/api/v1/market/summary", params={"market": "UK"}).json()
    finally:
        app.dependency_overrides.clear()
    assert body["market"] == "UK" and body["stocks"] == 0 and "No current data" in body["headline"]
