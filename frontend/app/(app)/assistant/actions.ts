"use server";

import { api, type AssistantAnswer, type ChatTurn, type Result } from "@/lib/api";

// A server action (POST), not a GET page: each question costs API tokens, so reloads and prefetches must not re-ask.
export async function askMind(question: string, history: ChatTurn[]): Promise<Result<AssistantAnswer>> {
  const q = question.trim();
  if (q.length < 3 || q.length > 2000) return { ok: false, status: 422, error: "Ask a question of 3 to 2000 characters." };
  return api<AssistantAnswer>("/api/v1/assistant", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question: q, history: history.slice(-20).map((t) => ({ ...t, content: t.content.slice(0, 8000) })) }),
  });
}
