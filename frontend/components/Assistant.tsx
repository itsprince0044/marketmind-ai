"use client";

import { useActionState } from "react";
import { askAssistant, type AskState } from "@/app/(app)/assistant/actions";
import { Notice, Panel } from "@/components/ui";
import type { AssistantAnswer } from "@/lib/api";
import { exchangeTime } from "@/lib/format";

const EXAMPLES = ["How is AAPL doing technically?", "What does the forecast for AAPL say, and can I trust it?",
  "Which stored stocks moved unusually on the last session?"];

export function Assistant() {
  const [state, action, pending] = useActionState<AskState, FormData>(askAssistant, null);

  return (
    <div className="space-y-4">
      <form action={action} className="space-y-2">
        <label htmlFor="question" className="sr-only">Question</label>
        <textarea
          id="question" name="question" required minLength={3} maxLength={2000} rows={3}
          defaultValue={state?.question} placeholder={`e.g. ${EXAMPLES[0]}`}
          className="w-full resize-y rounded border border-line bg-panel px-3 py-2 placeholder:text-muted focus:border-accent focus:outline-none"
        />
        <div className="flex flex-wrap items-center gap-2">
          <button type="submit" disabled={pending}
            className="rounded bg-accent px-4 py-1.5 font-medium text-on-accent disabled:opacity-60">
            {pending ? "Researching…" : "Ask"}
          </button>
          <span className="text-xs text-muted">Try: {EXAMPLES.slice(1).join(" · ")}</span>
        </div>
      </form>

      {pending && <p className="text-muted" aria-live="polite">Claude is querying the data. This can take 20–60 seconds.</p>}
      {!pending && state && (state.result.ok ? <Answer data={state.result.data} /> : <Notice>{state.result.error}</Notice>)}
    </div>
  );
}

function Answer({ data }: { data: AssistantAnswer }) {
  return (
    <div className="space-y-4">
      {data.note && <Notice kind="warn">{data.note}</Notice>}
      {data.answer && (
        <Panel title="Answer">
          <div className="whitespace-pre-wrap p-3 leading-relaxed"><Bold text={data.answer} /></div>
        </Panel>
      )}
      <Panel title={`Data the answer is based on (${data.tool_calls.length} tool calls)`}>
        {data.tool_calls.length === 0 ? (
          <p className="px-3 py-3 text-muted">No tools were used, so the answer contains no MarketMind data.</p>
        ) : (
          <ul className="text-xs">
            {data.tool_calls.map((c, i) => (
              <li key={i} className="flex flex-wrap justify-between gap-2 border-b border-line/60 px-3 py-1.5 last:border-0">
                <span className="num">{c.name}({Object.entries(c.input).map(([k, v]) => `${k}=${v}`).join(", ")})</span>
                <span className={c.ok ? "text-muted" : "text-down"}>
                  {c.ok ? (c.retrieved_at ? `read ${exchangeTime(c.retrieved_at, "America/New_York")}` : "ok") : c.error}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Panel>
      <p className="text-xs text-muted">
        {data.model} · {data.usage.input_tokens.toLocaleString()} input / {data.usage.output_tokens.toLocaleString()} output
        tokens · {data.disclaimer}
      </p>
    </div>
  );
}

/** Renders **bold** spans from the model's markdown as text, never as HTML. */
function Bold({ text }: { text: string }) {
  return text.split(/\*\*(.+?)\*\*/g).map((part, i) => (i % 2 ? <strong key={i}>{part}</strong> : part));
}
