"""Mind on Google Gemini: the free-tier fallback when no Anthropic key is set.

Same instructions, tools and answer shape as app.research.assistant.ask, over Gemini's REST API (no extra SDK).
"""

import logging
from datetime import datetime, timezone

import httpx

from app.research.assistant import DISCLAIMER, MAX_TURNS, SYSTEM, _run_tool, _tool_specs

log = logging.getLogger(__name__)
URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class GeminiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def gemini_schema(s: dict) -> dict:
    """MCP tool input schema -> the JSON-schema subset Gemini accepts: optional params become their plain type."""
    if "anyOf" in s:
        s = next((x for x in s["anyOf"] if x.get("type") != "null"), {"type": "string"})
    out = {k: s[k] for k in ("type", "description", "enum") if k in s}
    if "properties" in s:
        out["properties"] = {k: gemini_schema(v) for k, v in s["properties"].items()}
        if s.get("required"):
            out["required"] = s["required"]
    if "items" in s:
        out["items"] = gemini_schema(s["items"])
    return out


async def ask_gemini(http: httpx.AsyncClient, api_key: str, model: str, question: str,
                     history: list[dict] | None = None) -> dict:
    asked_at = datetime.now(timezone.utc)
    tools = [{"functionDeclarations": [{"name": t["name"], "description": t["description"],
                                        "parameters": gemini_schema(t["input_schema"])} for t in await _tool_specs()]}]
    contents = [{"role": "model" if t["role"] == "assistant" else "user", "parts": [{"text": t["content"]}]}
                for t in (history or [])[-20:] if t["content"].strip()]
    while contents and contents[0]["role"] != "user":
        contents.pop(0)
    contents.append({"role": "user", "parts": [{"text": f"(Asked {asked_at:%Y-%m-%d %H:%M} UTC)\n\n{question}"}]})
    trace, usage, finish = [], {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}, None

    for _ in range(MAX_TURNS):
        resp = await http.post(URL.format(model=model), headers={"x-goog-api-key": api_key}, timeout=120, json={
            "systemInstruction": {"parts": [{"text": SYSTEM}]}, "contents": contents, "tools": tools})
        if resp.status_code != 200:
            raise GeminiError(resp.status_code, _error(resp))
        data = resp.json()
        meta = data.get("usageMetadata") or {}
        usage["input_tokens"] += meta.get("promptTokenCount", 0)
        usage["output_tokens"] += meta.get("candidatesTokenCount", 0)
        cand = (data.get("candidates") or [{}])[0]
        finish = cand.get("finishReason")
        content = cand.get("content") or {"role": "model", "parts": []}
        contents.append(content)  # every part sent back as received (Gemini 3 needs its thought signatures)
        calls = [p["functionCall"] for p in content.get("parts", []) if "functionCall" in p]
        if not calls:
            break
        results = []
        for c in calls:
            text, entry = await _run_tool(c["name"], c.get("args") or {})
            trace.append(entry)
            results.append({"functionResponse": {"name": c["name"], **({"id": c["id"]} if "id" in c else {}),
                                                 "response": {"result": text}}})
        contents.append({"role": "user", "parts": results})  # one response per call, same order
    else:
        finish = "tool_use"
        log.warning("gemini assistant hit MAX_TURNS=%s", MAX_TURNS)

    answer = "\n\n".join(p["text"] for p in contents[-1].get("parts", [])
                         if "text" in p and not p.get("thought")).strip() if contents[-1]["role"] == "model" else ""
    notes = {"SAFETY": "The model declined to answer this question.", "MAX_TOKENS": "The answer was cut off at the length limit.",
             "tool_use": f"Stopped after {MAX_TURNS} rounds of tool calls without a final answer."}
    return {"question": question, "answer": answer, "note": notes.get(finish), "stop_reason": finish, "model": model,
            "tool_calls": trace, "usage": usage, "asked_at": asked_at.isoformat(), "disclaimer": DISCLAIMER}


def _error(resp: httpx.Response) -> str:
    try:
        return resp.json()["error"]["message"][:300]
    except (ValueError, KeyError, TypeError):
        return f"HTTP {resp.status_code}"
