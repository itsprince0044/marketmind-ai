import pytest

from app.services.ingestion import ingest_symbol
from app.services.scanner import Filters, scan
from conftest import AFTER_LAST_CLOSE, SESSIONS, FakeProvider, make_rows

N = 300


@pytest.fixture
def universe(db):
    flat = [50.0] * N
    data = {
        "UP": make_rows([100 * 1.002 ** i for i in range(N)]),  # steady climb, ends at 52w high
        "DOWN": make_rows([100 * 0.998 ** i for i in range(N)]),  # steady decline
        "SPIKE": make_rows(flat[:-1] + [56.0], [1_000_000] * (N - 1) + [5_000_000]),  # +12% on 5x volume
        "CHEAP": make_rows([5.0 + 0.01 * (i % 2) for i in range(N)]),
        "OLD": make_rows([20.0] * N, sessions=SESSIONS[:-3]),  # last bar 3 sessions ago
    }
    provider = FakeProvider(data)
    for symbol in data:
        ingest_symbol(db, provider, symbol, now=AFTER_LAST_CLOSE)
    return db


def symbols(result):
    return [r["symbol"] for r in result["results"]]


def test_gainers_and_losers(universe):
    res = scan(universe, AFTER_LAST_CLOSE, signal="gainers")
    assert symbols(res)[0] == "SPIKE"
    assert res["stale_symbols"] == ["OLD"] and "OLD" not in symbols(res)
    assert symbols(scan(universe, AFTER_LAST_CLOSE, signal="losers"))[0] == "DOWN"


def test_unusual_volume_and_move(universe):
    res = scan(universe, AFTER_LAST_CLOSE, signal="unusual_volume")
    assert symbols(res) == ["SPIKE"]
    assert res["results"][0]["relative_volume"] == pytest.approx(5.0)
    assert "NOT whether buyers or sellers" in res["signal_description"]
    # SPIKE's prior 60 changes are all zero, so its z-score is undefined (null), not infinite
    assert symbols(scan(universe, AFTER_LAST_CLOSE, signal="unusual_move")) == []


def test_52w_and_momentum(universe):
    near_high = symbols(scan(universe, AFTER_LAST_CLOSE, signal="near_52w_high"))
    assert "UP" in near_high and "DOWN" not in near_high
    assert "DOWN" in symbols(scan(universe, AFTER_LAST_CLOSE, signal="near_52w_low"))
    # sorted by 20-session return: SPIKE +12%, UP ~+4%
    assert symbols(scan(universe, AFTER_LAST_CLOSE, signal="bullish_momentum")) == ["SPIKE", "UP"]
    assert symbols(scan(universe, AFTER_LAST_CLOSE, signal="bearish_momentum")) == ["DOWN"]
    assert "UP" in symbols(scan(universe, AFTER_LAST_CLOSE, signal="rsi_overbought"))


def test_filters_sort_limit(universe):
    res = scan(universe, AFTER_LAST_CLOSE, filters=Filters(min_price=10), sort="close", ascending=True, limit=2)
    assert res["matches"] == 3 and len(res["results"]) == 2
    assert "CHEAP" not in symbols(res)
    assert [r["close"] for r in res["results"]] == sorted(r["close"] for r in res["results"])


def test_include_stale(universe):
    res = scan(universe, AFTER_LAST_CLOSE, include_stale=True, limit=100)
    old = next(r for r in res["results"] if r["symbol"] == "OLD")
    assert old["is_stale"] is True and res["symbols_scanned"] == 5


def test_empty_database(db):
    res = scan(db, AFTER_LAST_CLOSE, signal="gainers")
    assert res["results"] == [] and res["symbols_scanned"] == 0


def test_snapshot_cache_refreshes_after_ingestion(db):
    from app.services.scanner import latest_snapshot
    provider = FakeProvider({"AAA": make_rows([10.0] * 30), "BBB": make_rows([20.0] * 30)})
    ingest_symbol(db, provider, "AAA", "US", AFTER_LAST_CLOSE)
    assert list(latest_snapshot(db, "US", AFTER_LAST_CLOSE)["symbol"]) == ["AAA"]
    assert list(latest_snapshot(db, "US", AFTER_LAST_CLOSE)["symbol"]) == ["AAA"]  # cached
    ingest_symbol(db, provider, "BBB", "US", AFTER_LAST_CLOSE)
    assert list(latest_snapshot(db, "US", AFTER_LAST_CLOSE)["symbol"]) == ["AAA", "BBB"]
