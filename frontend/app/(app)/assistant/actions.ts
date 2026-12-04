"use server";

import { api, type AssistantAnswer, type Result } from "@/lib/api";

export type AskState = { question: string; result: Result<AssistantAnswer> } | null;

// A server action (POST), not a GET page: each question costs API tokens, so reloads and prefetches must not re-ask.
export async function askAssistant(_prev: AskState, form: FormData): Promise<AskState> {
  const question = String(form.get("question") ?? "").trim();
  if (question.length < 3 || question.length > 2000) {
    return { question, result: { ok: false, status: 422, error: "Ask a question of 3 to 2000 characters." } };
  }
  const result = await api<AssistantAnswer>("/api/v1/assistant", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  });
  return { question, result };
}
