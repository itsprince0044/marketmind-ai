from datetime import date, datetime, timezone

import pandas as pd

from app.models import Outlook
from app.studies import outlook
from test_forward import bar

UTC = timezone.utc


def test_outlook_uses_the_latest_week_end_and_builds_once(db):
    wed = datetime(2025, 7, 2, 22, tzinfo=UTC)  # mid-week: the last finished week ended Fri 27 Jun
    assert "not stored yet" in outlook.due(db, wed)[1]
    bar(db, "SPY", date(2025, 6, 27), 600.0)
    assert outlook.due(db, wed) == (date(2025, 6, 27), None)  # unlike the forward test, late is fine here
    outlook.save(db, {"as_of": "2025-06-27", "up": [], "down": []})
    assert "already stored" in outlook.due(db, wed)[1]
    outlook.save(db, {"as_of": "2025-06-27", "up": ["x"], "down": []})  # a rebuild replaces, never duplicates
    assert db.query(Outlook).count() == 1 and db.query(Outlook).one().payload["up"] == ["x"]


def test_signals_agreeing_counts_only_strong_ranks():
    r = pd.Series({"symbol": "AAA", "close": 10.0, "score": 0.8, "ret_5d": -2.0,
                   "model": 0.9, "momentum": 0.75, "reversal": 0.5})
    assert outlook._row(r, "up")["signals_agreeing"] == ["model", "momentum"]
    assert outlook._row(r.replace({0.9: 0.1, 0.75: 0.2}), "down")["signals_agreeing"] == ["model", "momentum"]


def test_outlook_endpoint_before_the_first_build(db):
    from fastapi.testclient import TestClient
    from app.main import app

    body = TestClient(app).get("/api/v1/outlook").json()
    assert body["available"] is False and "outlook" in body["reason"]
