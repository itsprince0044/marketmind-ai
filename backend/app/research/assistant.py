"""AI research assistant: Claude answers a question using the MarketMind MCP tools (in-process, no subprocess).

The answer's numbers come from tool results; the response lists every tool call with its retrieved_at time,
so the UI can show the evidence the model actually saw rather than trusting its citations.
"""

import logging
from datetime import datetime, timezone

import anthropic

from app.mcp_server import server

log = logging.getLogger(__name__)
MODEL = "claude-opus-5-5"
MAX_TURNS = 8

SYSTEM = """You are MarketMind's research assistant for stocks in the US, UK, India and the Philippines \
(tools take a `market` code: US, UK, IN, PH; default US). Answer using the tools; they serve stored \
end-of-day data, SEC filings and model forecasts from a local database.

Rules:
- Every number you state must come from a tool result in this conversation. Never use prices, news or \
figures from memory. If the tools don't have it, say so plainly.
- The data is end of day, not live. State the session date and currency of prices you quote (UK prices are \
often in pence, GBp). If data quality reports \
missing or stale sessions, say so.
- Structure the answer in three labelled parts where relevant: **Facts** (data and filings, with dates), \
**Interpretation** (what the indicators or events may mean, with the uncertainty), and **Model forecast** \
(only from forecast_report, always with the backtest verdict; next-day direction is close to random).
- Volume alone does not show buying or selling pressure; don't claim it does.
- No investment advice: don't tell the user to buy, sell or hold, and don't promise returns.
- Be concise: short paragraphs or bullets, no more than about 300 words unless the user asks for more."""

DISCLAIMER = "AI-generated research summary from stored data. It can be wrong; check the sources. Not investment advice."


async def _tool_specs() -> list[dict]:
    return [{"name": t.name, "description": t.description or "", "input_schema": t.input_schema}
            for t in await server.list_tools()]


async def _run_tool(name: str, args: dict) -> tuple[str, dict]:
    """Returns (content for Claude, trace entry). Tool failures go back to Claude as errors, never raised."""
    try:
        result = await server.call_tool(name, args)
        data = result.structured_content or {}
        text = "\n".join(c.text for c in result.content if c.type == "text")
        return text, {"name": name, "input": args, "ok": True, "retrieved_at": data.get("retrieved_at")}
    except Exception as exc:  # unknown tool, bad arguments or missing data: let the model see and report it
        return f"Error: {exc}", {"name": name, "input": args, "ok": False, "error": str(exc)}


async def ask(client: anthropic.AsyncAnthropic, question: str) -> dict:
    asked_at = datetime.now(timezone.utc)
    tools = await _tool_specs()
    # the date goes in the user turn, not the system prompt, so the system prompt + tools stay cacheable
    messages: list = [{"role": "user", "content": f"(Asked {asked_at:%Y-%m-%d %H:%M} UTC)\n\n{question}"}]
    trace, usage = [], {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}

    for _ in range(MAX_TURNS):
        response = await client.beta.messages.create(
            model=MODEL, max_tokens=16000, system=SYSTEM, tools=tools, messages=messages,
            output_config={"effort": "medium"}, cache_control={"type": "ephemeral"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        )
        for key in usage:
            usage[key] += getattr(response.usage, key, 0) or 0
        # append the full content (thinking blocks included) so the next turn sees an unedited history
        messages.append({"role": "assistant", "content": response.content})
        if response.stop_reason == "pause_turn":
            continue
        if response.stop_reason != "tool_use":
            break
        results = []
        for block in response.content:
            if block.type == "tool_use":
                content, entry = await _run_tool(block.name, block.input)
                trace.append(entry)
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": content,
                                "is_error": not entry["ok"]})
        messages.append({"role": "user", "content": results})  # all results in one message
    else:
        log.warning("assistant hit MAX_TURNS=%s", MAX_TURNS)

    answer = "\n\n".join(b.text for b in response.content if b.type == "text").strip()
    notes = {
        "refusal": "The model declined to answer this question.",
        "max_tokens": "The answer was cut off at the length limit.",
        "tool_use": f"Stopped after {MAX_TURNS} rounds of tool calls without a final answer.",
        "pause_turn": f"Stopped after {MAX_TURNS} rounds without a final answer.",
    }
    return {
        "question": question,
        "answer": answer,
        "note": notes.get(response.stop_reason),
        "stop_reason": response.stop_reason,
        "model": response.model,
        "tool_calls": trace,
        "usage": usage,
        "asked_at": asked_at.isoformat(),
        "disclaimer": DISCLAIMER,
    }
