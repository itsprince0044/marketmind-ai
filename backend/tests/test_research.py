import asyncio
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from app.main import app, get_claude
from app.mcp_server import server
from app.research.assistant import ask
from app.services.ingestion import ingest_symbol
from conftest import AFTER_LAST_CLOSE, FakeProvider, make_rows

call = lambda name, args: asyncio.run(server.call_tool(name, args))  # noqa: E731


@pytest.fixture
def stored(db):
    closes = [100 + i * 0.1 for i in range(300)]  # SYNTHETIC prices
    provider = FakeProvider({s: make_rows(closes) for s in ("AAA", "SPY")})
    for s in ("AAA", "SPY"):
        ingest_symbol(db, provider, s, now=AFTER_LAST_CLOSE)
    return db


def test_mcp_lists_tools_with_schemas():
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    assert set(tools) == {"market_overview", "search_stocks", "stock_analysis", "scan_stocks", "stock_news",
                          "forecast_report"}
    assert "gainers" in tools["scan_stocks"].input_schema["properties"]["signal"]["enum"]
    assert tools["stock_analysis"].input_schema["required"] == ["symbol"]


def test_tools_serve_stored_data_with_timestamps(stored):
    a = call("stock_analysis", {"symbol": "aaa"}).structured_content
    assert a["meta"]["symbol"] == "AAA" and a["latest"]["date"] == "2025-06-30" and a["retrieved_at"]
    assert len(a["recent_sessions"]) == 10
    assert a["data_quality"]["is_stale"] is True  # synthetic data ends in 2025: must be flagged, not hidden

    assert call("search_stocks", {"query": "A"}).structured_content["matches"][0]["symbol"] == "AAA"
    overview = call("market_overview", {}).structured_content
    assert "is_open" in overview["market_status"] and "end of day" in overview["source"]
    assert overview["stale_symbols_excluded"] == ["AAA", "SPY"]
    assert call("forecast_report", {"symbol": "AAA"}).structured_content["forecasts"] == []
    assert call("stock_news", {"symbol": "AAA"}).structured_content["items"] == []


def test_tool_errors(stored):
    with pytest.raises(Exception, match="no stored data"):
        call("stock_analysis", {"symbol": "ZZZ"})
    with pytest.raises(Exception, match="query must be"):
        call("search_stocks", {"query": "x;drop"})
    with pytest.raises(Exception):
        call("scan_stocks", {"signal": "not_a_signal"})


# ---- assistant loop with a scripted stand-in for the Claude API (no network) ----

def block(type_, **kw):
    return NS(type=type_, **kw)


def reply(stop, *content):
    return NS(stop_reason=stop, content=list(content), model="claude-opus-5-5",
              usage=NS(input_tokens=100, output_tokens=20, cache_read_input_tokens=0))


class FakeClaude:
    def __init__(self, replies):
        self.replies, self.requests = list(replies), []
        self.beta = NS(messages=NS(create=self.create))

    async def create(self, **kw):
        self.requests.append({**kw, "messages": list(kw["messages"])})
        return self.replies.pop(0)


def test_assistant_runs_tools_and_reports_trace(stored):
    fake = FakeClaude([
        reply("tool_use", block("thinking", thinking=""),
              block("tool_use", id="t1", name="stock_analysis", input={"symbol": "AAA"}),
              block("tool_use", id="t2", name="stock_analysis", input={"symbol": "ZZZ"})),
        reply("end_turn", block("text", text="**Facts** AAA closed at 129.90 on 2025-06-30.")),
    ])
    out = asyncio.run(ask(fake, "How is AAA doing?"))

    assert out["answer"].startswith("**Facts**") and out["note"] is None
    assert [(c["name"], c["ok"]) for c in out["tool_calls"]] == [("stock_analysis", True), ("stock_analysis", False)]
    assert out["tool_calls"][0]["retrieved_at"] and "no stored data" in out["tool_calls"][1]["error"]
    assert out["usage"]["input_tokens"] == 200

    first, second = fake.requests
    assert {t["name"] for t in first["tools"]} >= {"stock_analysis", "forecast_report"}
    assert first["model"] == "claude-opus-5-5" and first["fallbacks"] == "default"
    results = second["messages"][-1]["content"]  # both results returned together in one user message
    assert [r["tool_use_id"] for r in results] == ["t1", "t2"] and [r["is_error"] for r in results] == [False, True]
    assert '"symbol": "AAA"' in results[0]["content"]
    assert second["messages"][1]["content"][0].type == "thinking"  # history passed back unedited


def test_assistant_reports_refusal_and_turn_limit(stored):
    out = asyncio.run(ask(FakeClaude([reply("refusal")]), "question"))
    assert out["answer"] == "" and "declined" in out["note"]

    loop = reply("tool_use", block("tool_use", id="t", name="market_overview", input={}))
    out = asyncio.run(ask(FakeClaude([loop] * 8), "question"))
    assert "without a final answer" in out["note"] and len(out["tool_calls"]) == 8


def test_assistant_endpoint(stored):
    fake = FakeClaude([reply("end_turn", block("text", text="No data."))])
    app.dependency_overrides[get_claude] = lambda: fake
    try:
        client = TestClient(app)
        assert client.post("/api/v1/assistant", json={"question": "hi"}).status_code == 422  # too short
        body = client.post("/api/v1/assistant", json={"question": "What moved today?"}).json()
        assert body["answer"] == "No data." and body["tool_calls"] == [] and "Not investment advice" in body["disclaimer"]

        async def no_credentials(**_):
            raise TypeError("Could not resolve authentication method. Expected one of api_key ...")
        fake.beta.messages.create = no_credentials
        res = client.post("/api/v1/assistant", json={"question": "What moved today?"})
        assert res.status_code == 503 and "ANTHROPIC_API_KEY" in res.json()["detail"]
    finally:
        app.dependency_overrides.clear()
