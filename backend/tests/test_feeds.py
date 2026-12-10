from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient

from app.db import get_session
from app.main import app
from app.models import CorporateEvent
from app.providers.feeds import Feeds, parse_rss
from app.services.feeds import list_events, list_headlines, refresh_calendar, refresh_headlines
from app.services.ingestion import get_or_create_instrument
from conftest import AFTER_LAST_CLOSE

# Synthetic feed payloads (not real news or real corporate events).
RSS = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Chipmaker beats estimates - Example Wire</title><link>https://example.com/a</link>
  <pubDate>Mon, 30 Jun 2025 21:05:00 +0000</pubDate><source url="https://example.com">Example Wire</source></item>
<item><title>Bad link</title><link>javascript:alert(1)</link><pubDate>Mon, 30 Jun 2025 20:00:00 +0000</pubDate></item>
<item><title>No date</title><link>https://example.com/b</link></item>
<item><title>Index slips</title><link>https://www.other.org/c</link><pubDate>Mon, 30 Jun 2025 19:00:00 +0000</pubDate></item>
</channel></rss>"""


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr("app.services.feeds.PAUSE", 0)


def test_parse_rss_keeps_safe_dated_items_only():
    items = parse_rss(RSS)
    assert [i["title"] for i in items] == ["Chipmaker beats estimates", "Index slips"]  # publisher suffix stripped
    assert items[0]["publisher"] == "Example Wire" and items[1]["publisher"] == "other.org"  # host when no source
    assert items[0]["published_at"].isoformat() == "2025-06-30T21:05:00+00:00"


def test_headlines_stored_once_and_merged(db):
    seen = []
    feeds = Feeds(transport=httpx.MockTransport(lambda r: seen.append(r.url) or httpx.Response(200, text=RSS)))
    assert refresh_headlines(db, feeds, "US", AFTER_LAST_CLOSE) == 2  # market-wide
    assert refresh_headlines(db, feeds, "US", AFTER_LAST_CLOSE, "AAA") == 2
    assert refresh_headlines(db, feeds, "US", AFTER_LAST_CLOSE, "AAA") == 0  # nothing new
    assert seen[0].params["s"] == "^GSPC" and seen[1].params["s"] == "AAA"
    merged = list_headlines(db, "US")
    assert len(merged) == 2  # same links from both feeds shown once
    assert [h["title"] for h in list_headlines(db, "US", "AAA")] == ["Chipmaker beats estimates", "Index slips"]


def test_calendar_keeps_tracked_stocks_and_replaces_moved_dates(db):
    aaa = get_or_create_instrument(db, "AAA", "US")
    db.commit()
    earnings_day = {"value": "2025-07-02"}

    def handler(req):
        if "chart" in req.url.path:  # Yahoo: two past dividends
            return httpx.Response(200, json={"chart": {"result": [{
                "meta": {"currency": "USD", "longName": "AAA Corp", "exchangeTimezoneName": "America/New_York"},
                "events": {"dividends": {"1": {"amount": 0.25, "date": 1743600600},  # 2025-04-02 09:30 NY
                                         "2": {"amount": 0.26, "date": 1751463000}}}}]}})  # 2025-07-02
        day = req.url.params["date"]
        if req.url.path.endswith("earnings"):
            rows = [{"symbol": "AAA", "time": "time-after-hours", "fiscalQuarterEnding": "Jun/2025",
                     "epsForecast": "$1.10", "noOfEsts": "5"}, {"symbol": "ZZZ"}] if day == earnings_day["value"] else []
            return httpx.Response(200, json={"data": {"rows": rows}})
        rows = [{"symbol": "AAA", "dividend_Rate": 0.26, "payment_Date": "07/15/2025"}] if day == "2025-07-02" else []
        return httpx.Response(200, json={"data": {"calendar": {"rows": rows}}})

    feeds = Feeds(transport=httpx.MockTransport(handler))
    assert refresh_calendar(db, feeds, "US", AFTER_LAST_CLOSE)["failed"] == []
    events = list_events(db, "US", date(2025, 1, 1), date(2025, 7, 31))
    assert [(e["symbol"], e["kind"], str(e["date"])) for e in events] == [
        ("AAA", "ex_dividend", "2025-04-02"), ("AAA", "earnings", "2025-07-02"), ("AAA", "ex_dividend", "2025-07-02")]
    assert events[1]["details"]["timing"] == "after the close"  # untracked ZZZ not stored
    assert events[2]["source"] == "nasdaq" and events[2]["details"]["payment_date"] == "2025-07-15"

    earnings_day["value"] = "2025-07-09"  # report rescheduled
    refresh_calendar(db, feeds, "US", AFTER_LAST_CLOSE)
    dates = [str(e.event_date) for e in db.query(CorporateEvent).filter_by(instrument_id=aaa.id, kind="earnings")]
    assert dates == ["2025-07-09"]


def test_uk_dividends_in_pounds_and_coverage_note(db):
    get_or_create_instrument(db, "SHEL", "UK")
    db.commit()
    body = {"chart": {"result": [{"meta": {"currency": "GBp", "exchangeTimezoneName": "Europe/London"},
                                  "events": {"dividends": {"1": {"amount": 30.0, "date": 1747900800}}}}]}}
    feeds = Feeds(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body)))
    refresh_calendar(db, feeds, "UK", AFTER_LAST_CLOSE)
    [e] = list_events(db, "UK", date(2025, 1, 1), date(2025, 12, 31))
    assert e["amount"] == 0.3 and e["details"]["currency"] == "GBP"

    app.dependency_overrides[get_session] = lambda: db
    try:
        out = TestClient(app).get("/api/v1/calendar", params={"market": "UK", "days_back": 0}).json()
    finally:
        app.dependency_overrides.clear()
    assert "No free source for upcoming UK" in out["coverage"]


def test_og_image_any_attribute_order_and_only_http():
    from app.providers.feeds import parse_og_image
    assert parse_og_image('<meta content="https://x.com/a.jpg?w=1&amp;h=2" property="og:image">') == "https://x.com/a.jpg?w=1&h=2"
    assert parse_og_image("<meta name='ogImg' property='og:image' content='https://y.com/b.png'/>") == "https://y.com/b.png"
    assert parse_og_image('<meta property="og:image" content="javascript:alert(1)">') == ""
    assert parse_og_image('<meta property="og:title" content="https://z.com">') == ""
