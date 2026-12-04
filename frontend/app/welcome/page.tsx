import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { AuthForm } from "@/components/AuthForm";
import { HeroMark } from "@/components/HeroMark";
import { RisingChart } from "@/components/RisingChart";
import { ThemeToggle } from "@/components/ThemeToggle";
import { api, type MarketSummary, type Move, type User } from "@/lib/api";
import { pct, sessionDate } from "@/lib/format";

export const metadata: Metadata = { title: "The market, as it is" };

const PILLARS = [
  { n: "01", title: "Facts", body: "Prices, filings, headlines and dividend dates, each labelled with its source and time. Nothing invented." },
  { n: "02", title: "Context", body: "What moved, where the money went and what looks unusual, in plain words after every close." },
  { n: "03", title: "Odds", body: "Next-session forecasts shown as a range, with their real track record. Even when it says “coin flip”." },
];

export default function Welcome() {
  return (
    <div className="relative flex min-h-full flex-1 flex-col overflow-hidden">
      <Suspense fallback={null}><RedirectIfSignedIn /></Suspense>
      {/* faint dot grid: the "chart paper" the brand draws on */}
      <div aria-hidden className="pointer-events-none absolute inset-0 bg-[radial-gradient(var(--line)_1px,transparent_1px)] [background-size:22px_22px] [mask-image:linear-gradient(to_bottom,black,transparent_85%)]" />
      <RisingChart />

      <header className="relative mx-auto flex w-full max-w-6xl items-center justify-between px-5 py-5">
        <span className="flex items-center gap-2 text-base font-semibold tracking-tight">
          <HeroMark size={28} />
          <span>Market<span className="text-accent">Mind</span></span>
        </span>
        <ThemeToggle />
      </header>

      <main className="relative mx-auto grid w-full max-w-6xl flex-1 content-center gap-8 px-5 pb-10 pt-2 lg:grid-cols-[1.15fr_0.85fr] lg:gap-x-16 lg:gap-y-8 lg:pt-8">
        <section aria-labelledby="hero-title" className="lg:col-start-1 lg:row-start-1">
          <div className="mm-rise mb-6 flex items-center gap-4">
            <HeroMark size={64} />
            <span className="rounded-full border border-line bg-panel/80 px-3 py-1 text-xs text-muted">
              Updated after every close · US · UK · India
            </span>
          </div>
          <h1 id="hero-title" className="mm-rise text-[2.6rem] font-semibold leading-[1.04] tracking-tight sm:text-6xl" style={{ animationDelay: "150ms" }}>
            See the market<br /><span className="text-accent">as it is.</span>
          </h1>
          <p className="mm-rise mt-5 max-w-xl text-base leading-relaxed text-muted sm:text-lg" style={{ animationDelay: "300ms" }}>
            Real prices, sourced news and honest odds for 500+ US stocks plus the UK and India&apos;s leaders. Every number
            tells you where it came from, and every forecast shows how often it has been right.
          </p>
        </section>

        <section aria-label="Sign in or create an account" style={{ animationDelay: "350ms" }}
          className="mm-rise w-full max-w-md justify-self-center lg:col-start-2 lg:row-span-2 lg:row-start-1 lg:self-center lg:justify-self-end">
          <h2 className="mb-1 text-xl font-semibold">Start with the facts</h2>
          <p className="mb-4 text-sm text-muted">Sign in to open your dashboard, scanner, calendar and forecasts.</p>
          <AuthForm />
        </section>

        <ol className="grid gap-3 sm:grid-cols-3 lg:col-start-1 lg:row-start-2">
          {PILLARS.map((p, i) => (
            <li key={p.n} className="mm-rise rounded-lg border border-line bg-panel/80 p-4 backdrop-blur-sm" style={{ animationDelay: `${450 + i * 120}ms` }}>
              <div className="flex items-baseline gap-2">
                <span className="num text-xs text-accent">{p.n}</span>
                <h2 className="font-semibold">{p.title}</h2>
              </div>
              <p className="mt-1.5 text-xs leading-relaxed text-muted">{p.body}</p>
            </li>
          ))}
        </ol>
      </main>

      <Suspense fallback={<div className="h-[61px] border-t border-line bg-panel/80" />}><Tape /></Suspense>

      <footer className="relative border-t border-line px-5 py-4 text-center text-xs text-muted">
        End-of-day data for research and learning. Not investment advice: MarketMind shows what happened and how
        uncertain the next move is, never what to buy.
      </footer>
    </div>
  );
}

async function RedirectIfSignedIn() {
  if ((await api<User>("/api/v1/auth/me")).ok) redirect("/");
  return null;
}

/** Ticker tape of the latest close: real moves, labelled with date and source. */
async function Tape() {
  const res = await api<MarketSummary>("/api/v1/market/summary?market=US");
  const s = res.ok && res.data.breadth ? res.data : null;
  if (!s) return null;
  const seen = new Set<string>();
  const items = [...s.indexes, ...(s.gainers ?? []), ...(s.losers ?? []), ...(s.most_traded ?? []), ...(s.attention ?? [])]
    .filter((m: Move) => m.change_pct != null && !seen.has(m.symbol) && seen.add(m.symbol));
  const row = (hidden: boolean) => (
    <ul className="flex shrink-0 items-center gap-8 pr-8" aria-hidden={hidden || undefined}>
      {items.map((m) => (
        <li key={m.symbol} className="num flex items-baseline gap-2 whitespace-nowrap">
          <span className="font-medium">{m.symbol}</span>
          <span className={m.change_pct! >= 0 ? "text-up" : "text-down"}>{pct(m.change_pct)}</span>
        </li>
      ))}
    </ul>
  );
  return (
    <div className="relative border-t border-line bg-panel/80">
      <div className="mx-auto flex max-w-6xl items-center gap-4 px-5 pt-2.5 text-sm">
        <span className="shrink-0 rounded bg-raised px-2 py-0.5 text-xs text-muted">
          {s.session ? `Close of ${sessionDate(s.session)}` : "Latest close"}
        </span>
        <div className="relative flex-1 overflow-hidden [mask-image:linear-gradient(to_right,transparent,black_6%,black_94%,transparent)]">
          <div className="mm-marquee flex w-max">{row(false)}{row(true)}</div>
        </div>
      </div>
      <p className="mx-auto max-w-6xl px-5 pb-2 pt-1 text-[11px] text-muted">
        {s.headline} Prices: {s.data_source}.
      </p>
    </div>
  );
}
