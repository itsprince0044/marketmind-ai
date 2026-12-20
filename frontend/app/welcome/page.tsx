import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { AuthForm } from "@/components/AuthForm";
import { HeroMark } from "@/components/HeroMark";
import { RisingChart } from "@/components/RisingChart";
import { ThemeToggle } from "@/components/ThemeToggle";
import { api, type User } from "@/lib/api";

export const metadata: Metadata = { title: "Stock predictions, shown honestly" };

const PILLARS = [
  { n: "01", title: "Predict", body: "Every night: the chance each S&P 500 stock ends higher, buying at the open and selling at the close, or holding to the next close." },
  { n: "02", title: "Explain", body: "Every factor behind each prediction, from price trends to company filings, with which way it pushed." },
  { n: "03", title: "Prove", body: "How often each model was right, tested on years of past days and checked every day for real. Even when it is a coin flip." },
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
              Updated after every US close
            </span>
          </div>
          <h1 id="hero-title" className="mm-rise text-[2.6rem] font-semibold leading-[1.04] tracking-tight sm:text-6xl" style={{ animationDelay: "150ms" }}>
            Stock predictions,<br /><span className="text-accent">shown honestly.</span>
          </h1>
          <p className="mm-rise mt-5 max-w-xl text-base leading-relaxed text-muted sm:text-lg" style={{ animationDelay: "300ms" }}>
            The chance each of 500 US stocks rises tomorrow, every factor behind it,
            and how often the model has really been right.
          </p>
        </section>

        <section aria-label="Sign in or create an account" style={{ animationDelay: "350ms" }}
          className="mm-rise w-full max-w-md justify-self-center lg:col-start-2 lg:row-span-2 lg:row-start-1 lg:self-center lg:justify-self-end">
          <h2 className="mb-1 text-xl font-semibold">See today&apos;s predictions</h2>
          <p className="mb-4 text-sm text-muted">Sign in to open the predictions, their factors and their track record.</p>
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

      <footer className="relative border-t border-line px-5 py-4 text-center text-xs text-muted">
        Predictions from end-of-day data, for learning. Not investment advice: MarketMind shows what a model thinks
        and how often it was right, never what to buy.
      </footer>
    </div>
  );
}

async function RedirectIfSignedIn() {
  if ((await api<User>("/api/v1/auth/me")).ok) redirect("/");
  return null;
}
