import json
from datetime import date, datetime, timezone

import pytest

from app.models import CompanyProfile, Headline, Instrument
from app.services import insights
from app.services.ingestion import ingest_symbol
from conftest import AFTER_LAST_CLOSE, FakeProvider, make_rows


def test_group_of_picks_the_narrowest_range():
    assert insights.group_of("3674") == "Semiconductors"
    assert insights.group_of("2834") == "Health care"
    assert insights.group_of("1311") == "Energy"
    assert insights.group_of(None) == "Other" and insights.group_of("9999") == "Other"


@pytest.fixture
def stored(db, tmp_path, monkeypatch):
    closes = [100 + i * 0.1 for i in range(300)]  # SYNTHETIC prices
    provider = FakeProvider({"AAA": make_rows(closes), "BBB": make_rows(closes[::-1])})
    for s in ("AAA", "BBB"):
        ingest_symbol(db, provider, s, now=AFTER_LAST_CLOSE)
    ids = dict(db.query(Instrument.symbol, Instrument.id).all())
    db.add_all([CompanyProfile(instrument_id=ids["AAA"], cik="1", name="A", sic="3674"),
                CompanyProfile(instrument_id=ids["BBB"], cik="2", name="B", sic="6021")])
    db.commit()
    # SYNTHETIC filings: two fiscal years plus a 9-month YTD row that must be ignored
    (tmp_path / "AAA.json").write_text(json.dumps({
        "flows": {"rev": [["2023-01-01", "2023-12-31", 1000, "x"], ["2024-01-01", "2024-12-31", 1200, "x"],
                          ["2024-01-01", "2024-09-30", 900, "x"]],
                  "ni": [["2024-01-01", "2024-12-31", 240, "x"]], "cfo": [["2024-01-01", "2024-12-31", 300, "x"]]},
        "instants": {"equity": [["2024-12-31", 500, "x"]], "assets": [["2024-12-31", 1000, "x"]]},
        "shares": [["2024-12-31", 100, "x"]]}))
    monkeypatch.setattr(insights, "SEC_CACHE", tmp_path)
    monkeypatch.setattr(insights, "SPLIT_CACHE", tmp_path / "none")
    return db


def test_health_from_filings(stored):
    h = insights.health(stored, "AAA")
    c = {x["key"]: x for x in h["checks"]}
    assert h["fiscal_year_end"] == "2024-12-31"
    assert c["profit"]["value"] == "20% margin" and c["profit"]["level"] == "good"
    assert c["growth"]["value"] == "+20% sales" and c["cash"]["level"] == "good"
    assert c["debt"]["value"] == "50% owned outright"
    assert c["price"]["value"] == f"P/E {100 * 129.9 / 240:.0f}" and c["dividend"]["value"] == "none"
    assert insights.health(stored, "BBB")["checks"][0]["key"] == "dividend"  # no filings: price checks only


def test_no_price_to_profit_from_an_old_share_count(stored):
    f = insights.SEC_CACHE / "AAA.json"
    f.write_text(json.dumps(json.loads(f.read_text()) | {"shares": [["2015-12-31", 100, "x"]]}))
    insights._sec.cache_clear()
    assert "price" not in {c["key"] for c in insights.health(stored, "AAA")["checks"]}


def test_share_class_symbols_find_their_files(tmp_path, monkeypatch):
    (tmp_path / "BRK-B.json").write_text('{"cik": "1"}')
    monkeypatch.setattr(insights, "SEC_CACHE", tmp_path)
    assert insights.sec_facts("BRK.B") == {"cik": "1"}


def test_heatmap_and_why(stored):
    h = insights.heatmap(stored)
    assert {t["group"] for t in h["tiles"]} == {"Semiconductors", "Banks & lending"}
    assert "Semiconductors did best" in h["summary"]
    inst = stored.query(Instrument).filter_by(symbol="AAA").one()
    stored.add(Headline(market="US", symbol="AAA", title="AAA wins a contract", url="https://example.com/a",
                        published_at=datetime(2025, 6, 30, 14, tzinfo=timezone.utc), source="yahoo_rss"))
    stored.commit()
    assert [n["title"] for n in insights.why_moved(stored, inst, date(2025, 6, 30))] == ["AAA wins a contract"]
    assert insights.why_moved(stored, inst, date(2025, 6, 20)) == []


def test_starter_lists_explain_themselves(stored):
    lists = insights._starter_lists(stored, AFTER_LAST_CLOSE, "US")["lists"]
    assert all(l["how"] for l in lists)
    assert [i["symbol"] for i in next(l for l in lists if l["key"] == "growing")["items"]] == ["AAA"]


def test_uk_market_map_groups_by_index_sector(db):
    closes = [100 + i * 0.1 for i in range(300)]  # SYNTHETIC prices
    provider = FakeProvider({"TSCO": make_rows(closes), "HSBA": make_rows(closes[::-1]), "ISF": make_rows(closes)})
    for s in ("TSCO", "HSBA", "ISF"):
        ingest_symbol(db, provider, s, market="UK", now=AFTER_LAST_CLOSE)
    assert insights.listings()[("TSCO", "UK")] == ("Tesco", "Retail")
    h = insights.heatmap(db, "UK")
    assert {t["group"]: t["stocks"] for t in h["tiles"]} == {"Retail": 1, "Banks & lending": 1}  # index fund ISF left out
    assert all(t["worst"] == [] for t in h["tiles"])  # a one-stock group doesn't list it as best and worst
    assert "FTSE 100" in h["grouping"]
