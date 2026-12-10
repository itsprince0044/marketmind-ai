from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models import User
from app.services import practice, watchlist
from conftest import AFTER_LAST_CLOSE, FakeProvider, make_rows
from app.services.ingestion import ingest_symbol

NOW = AFTER_LAST_CLOSE


@pytest.fixture
def setup(db):
    closes = [100 + i * 0.1 for i in range(300)]  # SYNTHETIC prices; last day +0.1 (quiet)
    provider = FakeProvider({s: make_rows(closes) for s in ("AAA", "SPY")})
    for s in ("AAA", "SPY"):
        ingest_symbol(db, provider, s, now=NOW)
    user = User(email="p@example.com", name="P", password_hash="x")
    db.add(user)
    db.commit()
    return db, user.id


def test_buy_sell_and_cash(setup):
    db, uid = setup
    practice.trade(db, uid, "US", "AAA", "buy", NOW, amount=1000)
    p = practice.portfolio(db, uid, "US", NOW)
    pos = p["positions"][0]
    assert p["cash"] == 9000 and round(pos["value"], 6) == 1000 and pos["gain"] == pytest.approx(0)
    assert p["benchmark"]["symbol"] == "SPY" and p["benchmark"]["value"] == pytest.approx(10000)
    with pytest.raises(practice.PracticeError):
        practice.trade(db, uid, "US", "AAA", "buy", NOW, amount=9000.01)
    with pytest.raises(practice.PracticeError):
        practice.trade(db, uid, "US", "AAA", "sell", NOW, shares=pos["shares"] * 2)
    practice.trade(db, uid, "US", "AAA", "sell", NOW, shares=pos["shares"] / 2)
    practice.trade(db, uid, "US", "AAA", "sell", NOW)  # the rest
    p = practice.portfolio(db, uid, "US", NOW)
    assert p["positions"] == [] and p["cash"] == pytest.approx(10000) and len(p["trades"]) == 3
    with pytest.raises(practice.PracticeError):  # price too old to trade on
        practice.trade(db, uid, "US", "AAA", "buy", NOW + timedelta(days=30), amount=10)
    practice.reset(db, uid, "US")
    assert practice.portfolio(db, uid, "US", NOW)["trades"] == []


def test_watchlist_add_remove_and_alerts(setup):
    db, uid = setup
    watchlist.add(db, uid, "US", "aaa")
    watchlist.add(db, uid, "US", "AAA")  # twice is fine
    with pytest.raises(watchlist.WatchError):
        watchlist.add(db, uid, "US", "NOPE")
    assert watchlist.alert_count(db, uid, NOW) == 0
    w = watchlist.watchlist(db, uid, "US", NOW)
    assert [i["symbol"] for i in w["items"]] == ["AAA"] and w["alerts"] == []
    watchlist.remove(db, uid, "US", "AAA")
    assert watchlist.watchlist(db, uid, "US", NOW)["items"] == []


def test_alerts_for_big_move_and_range():
    from datetime import date
    from types import SimpleNamespace
    closes = [(date(2025, 6, d), 100 + (d % 2) * 0.5) for d in range(1, 21)] + [(date(2025, 6, 23), 110.0)]
    a = watchlist.alerts_for("AAA", closes, [], SimpleNamespace(range_low=99, range_high=102), date(2025, 6, 24))
    assert {x["kind"] for x in a} == {"big_move", "outside_range"}
    ev = [{"kind": "earnings", "date": date(2025, 6, 25), "details": {}, "amount": None}]
    assert "tomorrow" in watchlist.alerts_for("AAA", closes[:3], ev, None, date(2025, 6, 24))[0]["text"]


def test_personal_endpoints_need_a_signed_in_user(db):
    c = TestClient(app)
    assert c.get("/api/v1/watchlist").status_code == 401
    assert c.get("/api/v1/watchlist/alerts/count").json() == {"count": 0}
    assert c.post("/api/v1/practice/trade", json={"symbol": "AAA", "side": "buy", "amount": 5}).status_code == 401
