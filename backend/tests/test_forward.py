from datetime import date, datetime, timezone

import pytest

from app.models import ForwardPick, PriceBar
from app.services.ingestion import get_or_create_instrument
from app.studies import forward

UTC = timezone.utc  # NYSE closes 20:00 UTC and opens 13:30 UTC in summer


def bar(db, symbol, day, close):
    inst = get_or_create_instrument(db, symbol, "US")
    db.add(PriceBar(instrument_id=inst.id, session_date=day, open=close, high=close, low=close, close=close,
                    volume=1, source="test", adjustment="splits"))
    db.flush()


def test_due_only_after_the_last_session_of_a_week(db):
    assert "not the last session" in forward.due(db, datetime(2025, 6, 26, 22, tzinfo=UTC))[1]  # Thursday
    assert "less than" in forward.due(db, datetime(2025, 6, 27, 20, 30, tzinfo=UTC))[1]  # Friday, just closed
    assert "not stored yet" in forward.due(db, datetime(2025, 6, 28, 12, tzinfo=UTC))[1]  # no SPY price yet
    bar(db, "SPY", date(2025, 6, 27), 600.0)
    assert forward.due(db, datetime(2025, 6, 28, 12, tzinfo=UTC)) == (date(2025, 6, 27), None)
    assert "too late" in forward.due(db, datetime(2025, 6, 30, 14, tzinfo=UTC))[1]  # Monday open: never back-filled
    # July 4 2025 is a Friday holiday: Thursday is the week's last session
    bar(db, "SPY", date(2025, 7, 3), 620.0)
    assert forward.due(db, datetime(2025, 7, 4, 12, tzinfo=UTC)) == (date(2025, 7, 3), None)
    db.add(ForwardPick(model_version=forward.MODEL_VERSION, as_of=date(2025, 7, 3), symbol="AAA", rank=1, p=0.4,
                       entry_close=10.0, spy_entry_close=620.0))
    db.commit()
    assert "already stored" in forward.due(db, datetime(2025, 7, 4, 12, tzinfo=UTC))[1]


def test_scores_five_sessions_later_against_spy(db):
    db.add(ForwardPick(model_version=forward.MODEL_VERSION, as_of=date(2025, 6, 27), symbol="AAA", rank=1, p=0.4,
                       entry_close=100.0, spy_entry_close=600.0))
    db.commit()
    now = datetime(2025, 7, 8, tzinfo=UTC)
    assert forward.score_due(db, now) == 0  # exit day (Jul 7, skipping the Jul 4 holiday) not stored yet
    bar(db, "AAA", date(2025, 7, 7), 95.0)
    bar(db, "SPY", date(2025, 7, 7), 606.0)
    assert forward.score_due(db, now) == 1
    p = db.query(ForwardPick).one()
    assert p.exit_date == date(2025, 7, 7) and p.excess_pct == pytest.approx(-6.0)  # -5% vs +1%


def test_status_waits_for_52_weeks_then_applies_the_fixed_rule(db):
    assert forward.status(db)["verdict"] == "no lists yet"
    weeks = [date.fromordinal(date(2024, 1, 5).toordinal() + 7 * i) for i in range(52)]
    for i, w in enumerate(weeks):
        for k, x in enumerate((-1.0 + 0.3 * (i % 3), -0.5)):
            db.add(ForwardPick(model_version=forward.MODEL_VERSION, as_of=w, symbol=f"S{k}", rank=k + 1, p=0.4,
                               entry_close=1, spy_entry_close=1, excess_pct=x if i < 51 else None))
    db.commit()
    s = forward.status(db)
    assert s["weeks_scored"] == 51 and s["open_picks"] == 2 and s["verdict"].startswith("waiting")
    db.query(ForwardPick).filter(ForwardPick.excess_pct.is_(None)).update({"excess_pct": -0.6})
    db.commit()
    s = forward.status(db)
    assert s["weeks_scored"] == 52 and s["t_stat"] <= -2.0 and s["verdict"] == "PASSED"
