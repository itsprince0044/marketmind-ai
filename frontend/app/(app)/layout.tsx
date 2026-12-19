import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { LogoMark } from "@/components/Logo";
import { MainNav, MarketSwitcher } from "@/components/MarketSwitcher";
import { MarketBackdrop } from "@/components/MarketBackdrop";
import { Tape } from "@/components/Tape";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Notice } from "@/components/ui";
import { api, type User } from "@/lib/api";
import { signOut } from "@/lib/auth-actions";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <Suspense fallback={<div className="flex flex-1 items-center justify-center"><LogoMark size={40} /></div>}>
      <SignedIn>{children}</SignedIn>
    </Suspense>
  );
}

async function SignedIn({ children }: { children: React.ReactNode }) {
  // the real check: the proxy only saw that a cookie exists; this asks the backend whether it is a live session
  // both at once: each request is a round trip to the backend, so waiting for one before the other doubles the delay
  const [me, alerts] = await Promise.all([api<User>("/api/v1/auth/me"), api<{ count: number }>("/api/v1/watchlist/alerts/count")]);
  // only a rejected session signs you out; when the data service can't be reached, say so instead
  if (!me.ok && me.status === 401) redirect("/welcome");
  if (!me.ok) return <main className="mx-auto w-full max-w-xl flex-1 px-4 py-16"><Notice>{me.error}</Notice></main>;

  return (
    <>
      <header className="sticky top-0 z-10 border-b border-line bg-bg/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
          <Link href="/" className="flex items-center gap-2 font-semibold tracking-tight" aria-label="MarketMind home">
            <LogoMark size={24} />
            <span>Market<span className="text-accent">Mind</span></span>
          </Link>
          <Suspense fallback={<nav className="h-5 w-72" />}>
            <MainNav alerts={alerts.ok ? alerts.data.count : 0} />
            <MarketSwitcher />
          </Suspense>
          <div className="ml-auto flex w-full items-center gap-2 sm:w-auto">
            <form action="/search" className="flex-1 sm:w-56">
              <label htmlFor="q" className="sr-only">Search by symbol or company name</label>
              <input id="q" name="q" placeholder="Symbol or name, e.g. AAPL or Tesco" autoComplete="off" pattern="[A-Za-z0-9.&' \-]{1,40}"
                title="A ticker symbol or company name: letters, digits, spaces, . & ' or -"
                className="w-full rounded border border-line bg-panel px-3 py-1.5 placeholder:text-muted focus:border-accent focus:outline-none" />
            </form>
            {me.data.is_admin && (
              <Link href="/admin" className="rounded border border-accent/50 px-2.5 py-1.5 text-xs text-accent hover:bg-accent/10">Admin</Link>
            )}
            <ThemeToggle />
            <form action={signOut}>
              <button type="submit" title={`Signed in as ${me.data.email}`}
                className="rounded border border-line px-2.5 py-1.5 text-xs text-muted hover:border-muted hover:text-ink">
                Sign out
              </button>
            </form>
          </div>
        </div>
        <Suspense fallback={<div className="h-[29px] border-t border-line/60" />}><Tape compact /></Suspense>
      </header>
      <MarketBackdrop />
      <main className="mm-page mx-auto w-full max-w-7xl flex-1 px-4 py-6">{children}</main>
      <footer className="border-t border-line px-4 py-4 text-center text-xs text-muted">
        End-of-day market data (US, UK, India). For research only, not investment advice. Charts by TradingView Lightweight Charts.
      </footer>
    </>
  );
}
