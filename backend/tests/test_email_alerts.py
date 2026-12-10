from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import email_alerts
from app.main import app
from app.models import CorporateEvent, Instrument, User
from app.services import watchlist
from app.services.ingestion import ingest_symbol
from conftest import AFTER_LAST_CLOSE, FakeProvider, make_rows


@pytest.fixture
def user_with_alert(db):
    ingest_symbol(db, FakeProvider({"AAA": make_rows([100 + i * 0.1 for i in range(60)])}), "AAA", now=AFTER_LAST_CLOSE)
    iid = db.query(Instrument.id).filter_by(symbol="AAA").scalar()
    db.add(CorporateEvent(instrument_id=iid, kind="earnings", event_date=AFTER_LAST_CLOSE.date() + timedelta(days=2),
                          details={}, source="test"))
    u = User(email="ana@example.com", name="Ana <b>", password_hash="x")
    db.add(u)
    db.commit()
    watchlist.add(db, u.id, "US", "AAA")
    return db, u


def test_sends_once_a_day_and_only_when_enabled(user_with_alert):
    db, u = user_with_alert
    out = []
    assert email_alerts.send_due(db, AFTER_LAST_CLOSE, send=out.append)["sent"] == 0  # off by default
    p = email_alerts.pref(db, u.id)
    p.enabled = True
    db.commit()
    email_alerts.send_due(db, AFTER_LAST_CLOSE, send=out.append)
    email_alerts.send_due(db, AFTER_LAST_CLOSE, send=out.append)  # same day: nothing more
    assert len(out) == 1 and out[0]["To"] == "ana@example.com"
    assert "AAA reports earnings" in out[0].get_body(("plain",)).get_content()
    html = out[0].get_body(("html",)).get_content()
    assert "Ana &lt;b&gt;" in html and p.unsubscribe_token in html


def test_unsubscribe_link(user_with_alert, monkeypatch):
    db, u = user_with_alert
    p = email_alerts.pref(db, u.id)
    p.enabled = True
    db.commit()
    from app.db import get_session
    app.dependency_overrides[get_session] = lambda: db
    try:
        c = TestClient(app)
        assert c.post("/api/v1/email/unsubscribe", json={"token": "x" * 30}).status_code == 404
        assert c.post("/api/v1/email/unsubscribe", json={"token": p.unsubscribe_token}).json() == {"ok": True}
    finally:
        app.dependency_overrides.clear()
    db.refresh(p)
    assert p.enabled is False


def test_without_smtp_nothing_is_sent(user_with_alert):
    assert email_alerts.send_due(user_with_alert[0], AFTER_LAST_CLOSE) == {"sent": 0, "skipped": "not configured"}
