"use client";

import { useEffect, useRef, useState, useTransition } from "react";
import { askMind } from "@/app/(app)/assistant/actions";
import { Mind, type Mood } from "@/components/Mind";
import type { AssistantAnswer, ChatTurn } from "@/lib/api";
import { exchangeTime } from "@/lib/format";

type Msg = { role: "user" | "assistant"; content: string; meta?: AssistantAnswer; error?: string };

const STARTERS = [
  "What do the models say about the market today?",
  "Explain today's briefing like I'm new to stocks",
  "Which stocks do the 11 agents like this week, and how often are they right?",
  "How much could NVDA move tomorrow, and when are its earnings?",
  "What's the difference between a limit order and a market order?",
];

/** Chat with Mind. The conversation lives in this page only; each question is sent with the earlier turns. */
export function Assistant({ mood }: { mood: Mood }) {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [pending, start] = useTransition();
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => { // keep the newest message in view inside the chat box, without moving the page
    if (msgs.length && box.current) box.current.scrollTo({ top: box.current.scrollHeight, behavior: "smooth" });
  }, [msgs, pending]);

  function send(question: string) {
    const q = question.trim();
    if (q.length < 3 || pending) return;
    const history: ChatTurn[] = msgs.filter((m) => !m.error).map(({ role, content }) => ({ role, content }));
    setMsgs((m) => [...m, { role: "user", content: q }]);
    setText("");
    start(async () => {
      const res = await askMind(q, history);
      setMsgs((m) => [...m, res.ok
        ? { role: "assistant", content: res.data.answer || res.data.note || "I couldn't find an answer.", meta: res.data }
        : { role: "assistant", content: "", error: res.error }]);
    });
  }

  return (
    <div className="flex flex-col rounded-md border border-line bg-panel">
      <div ref={box} className="max-h-[60vh] min-h-48 space-y-4 overflow-y-auto p-3" aria-live="polite">
        {msgs.length === 0 && (
          <div className="space-y-3">
            <Bubble who="mind" mood={mood}>
              Hi, I&apos;m Mind. I can read everything in MarketMind: prices, the daily and weekly predictions and how
              often they were right, news, filings and earnings dates. Ask me anything, in plain words.
            </Bubble>
            <div className="flex flex-wrap gap-2 pl-12">
              {STARTERS.map((s) => (
                <button key={s} type="button" onClick={() => send(s)}
                  className="rounded-full border border-line px-3 py-1 text-left text-sm text-muted hover:border-accent hover:text-ink">
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}
        {msgs.map((m, i) => m.role === "user" ? (
          <div key={i} className="flex justify-end">
            <p className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-sm bg-accent px-3 py-2 text-on-accent">{m.content}</p>
          </div>
        ) : (
          <Bubble key={i} who="mind" mood={mood}>
            {m.error ? (m.error.includes("ANTHROPIC_API_KEY") ? <NoKey /> : <span className="text-down">{m.error}</span>) : <><Rich text={m.content} />{m.meta && <Sources a={m.meta} />}</>}
          </Bubble>
        ))}
        {pending && (
          <Bubble who="mind" mood={mood} thinking>
            <span className="mind-type text-lg leading-none text-accent" aria-label="Mind is reading the data"><span>•</span><span>•</span><span>•</span></span>
            <span className="ml-2 text-sm text-muted">reading the data… (20–60 s)</span>
          </Bubble>
        )}
      </div>
      <form className="flex gap-2 border-t border-line p-2" onSubmit={(e) => { e.preventDefault(); send(text); }}>
        <label htmlFor="ask-mind" className="sr-only">Message Mind</label>
        <textarea id="ask-mind" rows={1} value={text} maxLength={2000} placeholder="Ask Mind about a stock, the market or the app…"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(text); } }}
          className="min-h-10 flex-1 resize-none rounded border border-line bg-raised px-3 py-2 placeholder:text-muted focus:border-accent focus:outline-none" />
        <button type="submit" disabled={pending || text.trim().length < 3}
          className="rounded bg-accent px-4 font-medium text-on-accent disabled:opacity-50">Send</button>
      </form>
      <p className="border-t border-line px-3 py-1.5 text-xs text-muted">
        Mind answers only from MarketMind&apos;s stored data and shows what it read. It can be wrong, and it never gives
        personal investment advice. Each question uses AI tokens (40 a day per account).
      </p>
    </div>
  );
}

function Bubble({ mood, thinking = false, children }: { who: "mind"; mood: Mood; thinking?: boolean; children: React.ReactNode }) {
  return (
    <div className="flex items-start gap-2">
      <Mind size={40} mood={mood} thinking={thinking} />
      <div className="mm-rise max-w-[90%] rounded-2xl rounded-tl-sm border border-line bg-raised px-3 py-2 leading-relaxed">{children}</div>
    </div>
  );
}

/** The chat needs an Anthropic API key on the server; until then, point to the free way to ask Mind. */
function NoKey() {
  return (
    <div className="space-y-1.5">
      <p>I can&apos;t chat here yet: the website&apos;s chat needs a working Anthropic API key on the server, and it doesn&apos;t have one.</p>
      <p className="text-sm text-muted">
        Meanwhile, ask me in a Claude Code session in this project. It reads the same MarketMind data, on your Claude
        plan. To turn this chat on, add an Anthropic key, or a free Gemini key (<code>GEMINI_API_KEY</code>), to{" "}
        <code>backend/.env</code> and restart the API.
      </p>
    </div>
  );
}

function Sources({ a }: { a: AssistantAnswer }) {
  if (!a.tool_calls.length && !a.note) return null;
  return (
    <details className="mt-2 border-t border-line pt-1.5 text-xs text-muted">
      <summary className="cursor-pointer hover:text-ink">
        {a.note ?? `Read ${a.tool_calls.length} data source${a.tool_calls.length === 1 ? "" : "s"}`}
      </summary>
      <ul className="num mt-1 space-y-0.5">
        {a.tool_calls.map((c, i) => (
          <li key={i} className="flex flex-wrap justify-between gap-2">
            <span>{c.name}({Object.entries(c.input).map(([k, v]) => `${k}=${v}`).join(", ")})</span>
            <span className={c.ok ? "" : "text-down"}>{c.ok ? (c.retrieved_at ? `read ${exchangeTime(c.retrieved_at, "America/New_York")}` : "ok") : c.error}</span>
          </li>
        ))}
      </ul>
      <p className="mt-1">{a.disclaimer}</p>
    </details>
  );
}

/** The model's light markdown as text, never as HTML: paragraphs, "- " bullets and **bold**. */
function Rich({ text }: { text: string }) {
  return (
    <div className="space-y-2">
      {text.split(/\n{2,}/).map((para, i) => {
        const lines = para.split("\n");
        if (lines.every((l) => /^\s*[-*] /.test(l))) {
          return <ul key={i} className="list-disc space-y-0.5 pl-5">{lines.map((l, j) => <li key={j}><Bold text={l.replace(/^\s*[-*] /, "")} /></li>)}</ul>;
        }
        return <p key={i} className="whitespace-pre-wrap"><Bold text={para.replace(/^#+\s*/gm, "")} /></p>;
      })}
    </div>
  );
}

function Bold({ text }: { text: string }) {
  return text.split(/\*\*(.+?)\*\*/g).map((part, i) => (i % 2 ? <strong key={i}>{part}</strong> : part));
}
