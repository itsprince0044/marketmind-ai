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


def test_votes_split_into_bullish_and_bearish():
    r = pd.Series({"symbol": "AAA", "close": 10.0, "score": 0.8, "ret_5d": -2.0,
                   **{k: 0.5 for k in outlook.AGENTS}, "ai": 0.9, "momentum": 0.75, "value": 0.1, "quality": None})
    row = outlook._row(r)
    assert row["bullish"] == ["ai", "momentum"] and row["bearish"] == ["value"] and "quality" not in row["votes"]


def test_judge_weights_only_past_weeks_and_benches_bad_agents():
    dates = list(pd.date_range("2020-01-03", periods=60, freq="7D"))
    rows = []
    for i, t in enumerate(dates):
        for s in range(20):
            ex = s - 10.0  # stock s always does s-10 % vs SPY: higher s = better
            good, bad = s / 19, 1 - s / 19  # one agent ranks perfectly, one exactly backwards
            rows.append({"date": t, "symbol": f"S{s}", "excess": ex if i < 59 else float("nan"),
                         **{k: 0.5 for k in outlook.AGENTS}, "momentum": good, "reversal": bad})
    w, stats = outlook.judge(pd.DataFrame(rows), dates)
    assert stats.loc["momentum", "weight"] == 1.0 and stats.loc["reversal", "weight"] == 0.0
    first = w[w["date"] == dates[0]]  # no history yet: equal weights, so the two cancel out
    assert first["score"].max() - first["score"].min() < 1e-9
    last = w[w["date"] == dates[-1]].set_index("symbol")["score"]
    assert last.idxmax() == "S19" and last.idxmin() == "S0"


def test_outlook_endpoint_before_the_first_build(db):
    from fastapi.testclient import TestClient
    from app.main import app

    body = TestClient(app).get("/api/v1/outlook").json()
    assert body["available"] is False and "outlook" in body["reason"]
