from datetime import date, datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

import app.providers.sec_edgar as sec
from app.db import get_session
from app.main import app, get_sec_provider
from app.models import CompanyProfile, NewsItem
from app.providers.base import ProviderError
from app.services.ingestion import ingest_symbol
from app.services.news import assess, categorize, ingest_news, list_news, reaction_session, text_tone
from conftest import AFTER_LAST_CLOSE, SESSIONS, FakeProvider, make_rows

# ---- a fake SEC EDGAR (synthetic filings, not real ones) ----
ARCHIVE = "/Archives/edgar/data/320193"
FILINGS = [  # newest first, like EDGAR
    {"accessionNumber": "0000320193-25-000010", "form": "8-K", "items": "2.02,9.01",
     "acceptanceDateTime": "2025-06-26T16:30:00.000Z", "filingDate": "2025-06-26", "reportDate": "2025-06-26",
     "primaryDocument": "aapl-8k.htm"},
    {"accessionNumber": "0000320193-25-000009", "form": "4", "items": "",
     "acceptanceDateTime": "2025-06-20T18:00:00.000Z", "filingDate": "2025-06-20", "reportDate": "2025-06-18",
     "primaryDocument": "xslF345X05/wk-form4.xml"},
    {"accessionNumber": "0000320193-25-000008", "form": "S-8", "items": "",
     "acceptanceDateTime": "2025-06-15T10:00:00.000Z", "filingDate": "2025-06-15", "reportDate": "",
     "primaryDocument": "s8.htm"},
    {"accessionNumber": "0000320193-25-000007", "form": "8-K", "items": "4.02",
     "acceptanceDateTime": "2025-06-10T08:00:00.000Z", "filingDate": "2025-06-10", "reportDate": "2025-06-09",
     "primaryDocument": "restate.htm"},
    {"accessionNumber": "0000320193-23-000001", "form": "10-K", "items": "",
     "acceptanceDateTime": "2023-11-03T06:00:00.000Z", "filingDate": "2023-11-03", "reportDate": "2023-09-30",
     "primaryDocument": "10k.htm"},
]
PRESS_RELEASE = ("<html><script>ignore()</script><p>Record revenue and strong growth. Revenue increased 12%, "
                 "margins improved, services grew to a record, results exceeded guidance, robust demand, "
                 "strong momentum, expanded buyback.</p><p>Forward-looking statements: risks, litigation, "
                 "adverse decline, losses, weak demand, delays.</p></html>")
FORM4 = """<?xml version="1.0"?><ownershipDocument>
  <aff10b5One>0</aff10b5One>
  <reportingOwner><reportingOwnerId><rptOwnerName>DOE JANE</rptOwnerName></reportingOwnerId>
    <reportingOwnerRelationship><isDirector>1</isDirector></reportingOwnerRelationship></reportingOwner>
  <nonDerivativeTable><nonDerivativeTransaction>
    <transactionDate><value>2025-06-18</value></transactionDate>
    <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
    <transactionAmounts><transactionShares><value>1000</value></transactionShares>
      <transactionPricePerShare><value>150.5</value></transactionPricePerShare>
      <transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode></transactionAmounts>
  </nonDerivativeTransaction></nonDerivativeTable></ownershipDocument>"""


def sec_handler(request: httpx.Request) -> httpx.Response:
    assert "@" in request.headers["User-Agent"]
    path = request.url.path
    routes = {
        "/files/company_tickers.json": {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}},
        "/submissions/CIK0000320193.json": {
            "name": "Apple Inc.", "sic": "3571", "sicDescription": "Electronic Computers",
            "filings": {"recent": {k: [f[k] for f in FILINGS] for k in FILINGS[0]}},
        },
        f"{ARCHIVE}/000032019325000010/index.json": {"directory": {"item": [{"name": "aapl-8k.htm"}, {"name": "ex99-1.htm"}]}},
        f"{ARCHIVE}/000032019325000007/index.json": {"directory": {"item": [{"name": "restate.htm"}]}},
    }
    if path in routes:
        return httpx.Response(200, json=routes[path])
    if path == f"{ARCHIVE}/000032019325000010/ex99-1.htm":
        return httpx.Response(200, text=PRESS_RELEASE)
    if path == f"{ARCHIVE}/000032019325000009/wk-form4.xml":
        return httpx.Response(200, text=FORM4)
    return httpx.Response(404)  # e.g. restate.htm: enrichment fails, filing is still kept


@pytest.fixture
def edgar(monkeypatch):
    monkeypatch.setattr(sec, "MIN_INTERVAL", 0)
    return sec.SecEdgarProvider("MarketMind tests test@example.com", transport=httpx.MockTransport(sec_handler))


def prices(moves: dict[str, float]):
    closes, c = [], 100.0
    for d in SESSIONS[-300:]:
        c *= 1 + moves.get(d.isoformat(), 0)
        closes.append(round(c, 4))
    return make_rows(closes)


@pytest.fixture
def stored(db, edgar):
    # synthetic prices: AAPL +5% and SPY +0.5% on 2025-06-27, the session after the earnings filing
    fake = FakeProvider({"AAPL": prices({"2025-06-27": 0.05}), "SPY": prices({"2025-06-27": 0.005})})
    for s in ("AAPL", "SPY"):
        ingest_symbol(db, fake, s, now=AFTER_LAST_CLOSE)
    run = ingest_news(db, edgar, "AAPL", AFTER_LAST_CLOSE)
    return db, run


# ---- unit tests ----

def test_categorize():
    assert categorize("8-K", "2.02,9.01") == ("earnings", "8-K: Results of operations and financial condition")
    assert categorize("8-K", "5.02,1.03")[0] == "bankruptcy"  # most significant item wins
    assert categorize("8-K", "9.01") == ("other_8k", "8-K")
    assert categorize("4", "")[0] == "insider_transaction"
    assert categorize("S-8", "") is None


def test_acceptance_time_is_eastern():
    t = sec.parse_acceptance("2025-06-26T16:30:00.000Z")
    assert t.utcoffset().total_seconds() == -4 * 3600  # EDT in June
    assert t.hour == 16


def test_reaction_session():
    et = sec.EASTERN
    assert reaction_session(datetime(2025, 6, 26, 16, 30, tzinfo=et), "XNYS") == (date(2025, 6, 27), "after the close")
    assert reaction_session(datetime(2025, 6, 10, 8, 0, tzinfo=et), "XNYS") == (date(2025, 6, 10), "before the open")
    assert reaction_session(datetime(2025, 6, 10, 11, 0, tzinfo=et), "XNYS") == (date(2025, 6, 10), "during trading hours")
    assert reaction_session(datetime(2025, 7, 4, 9, 0, tzinfo=et), "XNYS") == (date(2025, 7, 7), "on a non-trading day")


def test_text_tone_drops_trailing_boilerplate():
    tone = text_tone(sec.html_to_text(PRESS_RELEASE))
    assert tone["negative"] == 0 and tone["positive"] >= 10
    assert "record" in tone["top_positive"]


def test_assess_rules():
    up = {"session": "2025-06-27", "change_pct": 5.0, "spy_change_pct": 0.5, "abnormal_pct": 4.5, "relative_volume": 2.0}
    down = {**up, "change_pct": -4.0, "abnormal_pct": -4.5}
    flat = {**up, "change_pct": 0.6, "abnormal_pct": 0.1}
    assert assess("earnings", {}, up, "after the close")[0] == "bullish"
    assert assess("earnings", {}, flat, "after the close")[0] == "uncertain"
    assert assess("earnings", {}, None, "after the close")[0] == "uncertain"
    # strong tone alone never decides
    assert assess("earnings", {"tone": {"positive": 30, "negative": 1, "top_positive": [], "top_negative": []}}, None, "")[0] == "uncertain"
    # tone and reaction disagree
    assert assess("earnings", {"tone": {"positive": 1, "negative": 30, "top_positive": [], "top_negative": []}}, up, "")[0] == "uncertain"
    assert assess("restatement", {}, flat, "")[0] == "bearish"
    assert assess("restatement", {}, up, "")[0] == "uncertain"  # market disagreed with the usual reading
    sale = {"insider": {"buy_shares": 0, "sell_shares": 500, "rule_10b5_1": True}}
    label, reasons = assess("insider_transaction", sale, flat, "")
    assert label == "uncertain" and "10b5-1" in reasons[0]


# ---- ingestion + reading ----

def test_ingest_news(stored):
    db, run = stored
    assert (run.status, run.rows_stored) == ("ok", 3)  # S-8 skipped, 2023 10-K outside lookback
    assert len(run.report["issues"]) == 1  # restatement text 404
    profile = db.scalar(select(CompanyProfile))
    assert (profile.cik, profile.name, profile.sic_description) == ("0000320193", "Apple Inc.", "Electronic Computers")
    form4 = db.scalar(select(NewsItem).where(NewsItem.form == "4"))
    assert form4.title == "Form 4: DOE JANE (Director) bought 1,000 shares (~$150,500)"
    assert form4.event_date == date(2025, 6, 18) and form4.url.endswith("xslF345X05/wk-form4.xml")


def test_ingest_is_deduplicated(stored, edgar):
    db, _ = stored
    run = ingest_news(db, edgar, "AAPL", AFTER_LAST_CLOSE)
    assert run.rows_stored == 0
    assert db.scalar(select(func.count()).select_from(NewsItem)) == 3


def test_unknown_symbol(db, edgar):
    with pytest.raises(ProviderError) as exc:
        ingest_news(db, edgar, "ZZZZ", AFTER_LAST_CLOSE)
    assert exc.value.status_code == 404


def test_list_news_assessments(stored):
    db, _ = stored
    items = {i["category"]: i for i in list_news(db, AFTER_LAST_CLOSE, symbol="AAPL")}
    earnings = items["earnings"]
    assert earnings["reaction_session"] == date(2025, 6, 27) and earnings["published_timing"] == "after the close"
    r = earnings["facts"]["reaction"]
    assert (r["change_pct"], r["spy_change_pct"], r["abnormal_pct"]) == (5.0, 0.5, 4.5)
    assert earnings["assessment"]["label"] == "bullish"
    assert earnings["published_at"] == "2025-06-26T16:30:00-04:00"
    assert items["insider_transaction"]["assessment"]["label"] == "bullish"
    restatement = items["restatement"]
    assert restatement["assessment"]["label"] == "bearish"
    assert any("could not be read" in r for r in restatement["assessment"]["reasons"])

    only_bearish = list_news(db, AFTER_LAST_CLOSE, label="bearish")
    assert [i["category"] for i in only_bearish] == ["restatement"]


# ---- API ----

@pytest.fixture
def client(db):
    app.dependency_overrides[get_session] = lambda: db
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_stock_news_endpoint(client, db, edgar):
    app.dependency_overrides[get_sec_provider] = lambda: edgar
    body = client.get("/api/v1/stocks/aapl/news").json()
    # today's date: the synthetic mid-2025 filings are outside the 365-day lookback, so nothing new is stored
    assert body["refresh_error"] is None and body["items"] == []
    ingest_news(db, edgar, "AAPL", AFTER_LAST_CLOSE)
    body = client.get("/api/v1/stocks/aapl/news", params={"refresh": False}).json()
    assert len(body["items"]) == 3
    assert body["items"][0]["category"] == "earnings"
    # no prices stored in this test, so the reaction is honestly missing
    assert body["items"][0]["facts"]["reaction"] is None
    assert client.get("/api/v1/news", params={"category": "earnings"}).json()["items"][0]["symbol"] == "AAPL"
    assert client.get("/api/v1/news", params={"label": "nope"}).status_code == 422


def test_stock_news_without_user_agent(client):
    app.dependency_overrides[get_sec_provider] = lambda: None
    body = client.get("/api/v1/stocks/AAPL/news").json()
    assert body["refresh_error"] == "SEC_USER_AGENT is not configured" and body["items"] == []


def test_categories_endpoint(client):
    assert "insider_transaction" in client.get("/api/v1/news/categories").json()


def test_provider_requires_contact():
    with pytest.raises(ProviderError):
        sec.SecEdgarProvider("")
