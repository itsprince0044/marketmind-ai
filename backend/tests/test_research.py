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
                          "forecast_report", "daily_briefing", "weekly_outlook", "latest_headlines",
                          "earnings_calendar", "model_accuracy", "app_guide", "stock_summary", "company_health", "market_map"}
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


def test_chat_history_is_sent_before_the_new_question(stored):
    fake = FakeClaude([reply("end_turn", block("text", text="ok"))])
    history = [{"role": "assistant", "content": "Hi, I'm Mind."},  # a leading assistant turn is dropped
               {"role": "user", "content": "Tell me about AAA"}, {"role": "assistant", "content": "AAA is ..."}]
    asyncio.run(ask(fake, "And its range?", history))
    msgs = fake.requests[0]["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant", "user"]
    assert msgs[0]["content"] == "Tell me about AAA" and msgs[-1]["content"].endswith("And its range?")


def test_briefing_without_forecasts_says_so(stored):
    body = TestClient(app).get("/api/v1/briefing").json()
    assert body["available"] is False and "No daily forecasts" in body["reason"]
    assert call("daily_briefing", {}).structured_content["available"] is False
    assert "Scanner (/scanner)" in call("app_guide", {}).structured_content["pages"]


def test_briefing_words_never_overstate():
    from app.services.briefing import lean
    assert lean(0.51) == "coin flip" and lean(0.46) == "slight lean down" and lean(0.60) == "leans up"


# ---- Gemini fallback, with a scripted stand-in for Google's API (no network) ----

def test_gemini_schema_flattens_optional_params():
    from app.research.gemini import gemini_schema
    s = {"type": "object", "title": "x", "required": ["symbol"], "properties": {
        "symbol": {"type": "string", "title": "Symbol"},
        "market": {"anyOf": [{"enum": ["US", "UK"], "type": "string"}, {"type": "null"}], "default": "US"}}}
    assert gemini_schema(s) == {"type": "object", "required": ["symbol"], "properties": {
        "symbol": {"type": "string"}, "market": {"type": "string", "enum": ["US", "UK"]}}}


def test_gemini_runs_tools_and_reports_trace(stored):
    import json
    import httpx
    from app.research.gemini import ask_gemini
    sent = []
    replies = [
        {"candidates": [{"finishReason": "STOP", "content": {"role": "model", "parts": [
            {"functionCall": {"id": "c1", "name": "stock_analysis", "args": {"symbol": "AAA"}}, "thoughtSignature": "sig"}]}}],
         "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 5}},
        {"candidates": [{"finishReason": "STOP", "content": {"role": "model", "parts": [
            {"text": "thinking", "thought": True}, {"text": "**Facts** AAA closed at 129.90."}]}}]},
    ]

    def handler(req: httpx.Request) -> httpx.Response:
        sent.append(json.loads(req.content))
        assert req.headers["x-goog-api-key"] == "k"
        return httpx.Response(200, json=replies.pop(0))

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            return await ask_gemini(http, "k", "gemini-test", "How is AAA?", [{"role": "user", "content": "hi"},
                                                                              {"role": "assistant", "content": "hello"}])
    out = asyncio.run(run())
    assert out["answer"] == "**Facts** AAA closed at 129.90." and out["note"] is None
    assert [(c["name"], c["ok"]) for c in out["tool_calls"]] == [("stock_analysis", True)]
    first, second = sent
    assert [c["role"] for c in first["contents"]] == ["user", "model", "user"] and "Mind" in first["systemInstruction"]["parts"][0]["text"]
    assert second["contents"][-2]["parts"][0]["thoughtSignature"] == "sig"  # model turn sent back unedited
    resp = second["contents"][-1]["parts"][0]["functionResponse"]
    assert resp["id"] == "c1" and resp["name"] == "stock_analysis" and '"AAA"' in resp["response"]["result"]


def test_after_days_like_counts_only_bigger_moves_the_same_way():
    from app.services.briefing import after_days_like
    closes = [100.0]
    for i in range(400):  # SYNTHETIC: every 10th day falls 3% and the next day rises; other days +0.1%
        closes.append(closes[-1] * (0.97 if i % 10 == 0 else 1.001))
    closes.append(closes[-1] * 0.971)  # today: -2.9%, so every -3% day counts
    h = after_days_like(closes)
    assert h["days"] == 40 and h["next_up"] == 1.0 and h["all_up"] > 0.85
    assert after_days_like(closes[:-1] + [closes[-2] * 1.001]) is None  # a quiet day: no comparison


def test_stock_note_endpoint(stored):
    body = TestClient(app).get("/api/v1/stocks/AAA/note").json()
    assert body["available"] and body["lines"][0]["kind"] == "what" and "AAA rose" in body["lines"][0]["text"]
    assert TestClient(app).get("/api/v1/stocks/ZZZ/note").json()["available"] is False
