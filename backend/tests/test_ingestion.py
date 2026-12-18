import pytest
from sqlalchemy import func, select

from app.models import IngestionRun, Instrument, PriceBar
from app.providers.base import ProviderError
from app.services.ingestion import ingest_symbol
from conftest import AFTER_LAST_CLOSE, FakeProvider, make_rows


def bar_count(db):
    return db.scalar(select(func.count()).select_from(PriceBar))


def test_full_then_incremental(db):
    rows = make_rows([100 + i for i in range(30)])
    provider = FakeProvider({"AAPL": rows[:25]})
    run = ingest_symbol(db, provider, "aapl", now=AFTER_LAST_CLOSE)
    assert (run.mode, run.status, run.rows_stored) == ("full", "ok", 25)
    assert provider.calls[-1] == ("AAPL", None)

    provider.data["AAPL"] = rows
    run = ingest_symbol(db, provider, "AAPL", now=AFTER_LAST_CLOSE)
    assert run.mode == "incremental"
    assert provider.calls[-1][1].isoformat() == rows[20]["date"]  # re-fetches last 5 stored sessions
    assert bar_count(db) == 30  # overlap upserted, not duplicated
    inst = db.scalar(select(Instrument))
    assert (inst.symbol, inst.mic_code, inst.calendar_code) == ("AAPL", "XNGS", "XNYS")


def test_rejected_rows_are_audited_not_stored(db):
    rows = make_rows([100.0] * 10)
    rows[3]["volume"] = "-1"
    run = ingest_symbol(db, FakeProvider({"AAPL": rows}), "AAPL", now=AFTER_LAST_CLOSE)
    assert (run.rows_received, run.rows_stored, run.rows_rejected) == (10, 9, 1)
    assert run.report["rejected"][0]["date"] == rows[3]["date"]
    assert bar_count(db) == 9


def test_split_triggers_full_refetch(db):
    before = make_rows([200.0] * 20)
    ingest_symbol(db, FakeProvider({"AAPL": before}), "AAPL", now=AFTER_LAST_CLOSE)
    after_split = make_rows([100.0] * 20)  # provider re-adjusted all history after a 2:1 split
    run = ingest_symbol(db, FakeProvider({"AAPL": after_split}), "AAPL", now=AFTER_LAST_CLOSE)
    assert run.mode == "full_refetch"
    assert set(db.scalars(select(PriceBar.close))) == {100.0}


def test_provider_error_is_recorded_and_raised(db):
    with pytest.raises(ProviderError):
        ingest_symbol(db, FakeProvider({}), "ZZZZ", now=AFTER_LAST_CLOSE)
    run = db.scalar(select(IngestionRun))
    assert (run.symbol, run.status) == ("ZZZZ", "error")
    assert db.scalar(select(func.count()).select_from(Instrument)) == 0


def test_full_load_drops_history_before_an_impossible_jump(db):
    closes = [10.0] * 5 + [500.0, 510.0, 250.0, 255.0]  # 50x overnight is a unit error; a real 51% crash stays
    run = ingest_symbol(db, FakeProvider({"AAA": make_rows(closes)}), "AAA", now=AFTER_LAST_CLOSE)
    stored = db.scalars(select(PriceBar.close).order_by(PriceBar.session_date)).all()
    assert stored == [500.0, 510.0, 250.0, 255.0] and run.rows_stored == 4
