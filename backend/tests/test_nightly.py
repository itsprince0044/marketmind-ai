from datetime import date, datetime, timezone

from app.forecast import nightly_due
from app.models import Prediction
from app.services.ingestion import get_or_create_instrument
from conftest import AFTER_LAST_CLOSE

UTC = timezone.utc  # NYSE: last session Mon 2025-06-30 closes 20:00 UTC; next opens Tue 13:30 UTC


def test_nightly_runs_once_between_close_and_open(db):
    assert "closed less than" in nightly_due(db, "US", datetime(2025, 6, 30, 20, 30, tzinfo=UTC))
    assert nightly_due(db, "US", AFTER_LAST_CLOSE) is None  # due
    assert "already open" in nightly_due(db, "US", datetime(2025, 7, 1, 14, 0, tzinfo=UTC))

    inst = get_or_create_instrument(db, "AAA", "US")
    db.add(Prediction(instrument_id=inst.id, model_version="m", made_at=AFTER_LAST_CLOSE,
                      as_of_session=date(2025, 6, 30), target_session=date(2025, 7, 1), horizon="1d", p_up=0.5,
                      last_close=10.0, range_low=9.0, range_high=11.0, train_rows=1, inputs={}))
    db.commit()
    assert "already made" in nightly_due(db, "US", AFTER_LAST_CLOSE)
    assert "already made" not in (nightly_due(db, "UK", AFTER_LAST_CLOSE) or "")  # tracked per market


def test_failed_stocks_are_retried(db, monkeypatch):
    import app.forecast as f
    calls = []

    def fake_ingest(session, provider, symbol, market):
        calls.append(symbol)
        return type("Run", (), {"status": "error" if symbol == "BBB" and calls.count("BBB") < 2 or symbol == "CCC" else "ok"})()

    monkeypatch.setattr(f, "ingest_symbol", fake_ingest)
    monkeypatch.setattr(f.time, "sleep", lambda s: None)
    assert f.ingest_all(db, None, ["AAA", "BBB", "CCC"], "US", 0) == ["CCC"]  # BBB works the second time
    assert calls == ["AAA", "BBB", "CCC", "BBB", "CCC", "CCC"]


def test_api_answers_are_remembered_until_new_data(db):
    from app.main import remembered
    made = []
    make = lambda: made.append(1) or len(made)  # noqa: E731
    assert remembered(db, ("k",), make) == 1 and remembered(db, ("k",), make) == 1  # worked out once
    inst = get_or_create_instrument(db, "AAA", "US")
    db.add(Prediction(instrument_id=inst.id, model_version="m", made_at=AFTER_LAST_CLOSE,
                      as_of_session=date(2025, 6, 30), target_session=date(2025, 7, 1), horizon="1d", p_up=0.5,
                      last_close=10.0, range_low=9.0, range_high=11.0, train_rows=1, inputs={}))
    db.commit()
    assert remembered(db, ("k",), make) == 2  # a new forecast: worked out again
