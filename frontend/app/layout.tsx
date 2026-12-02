import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import Link from "next/link";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: { default: "MarketMind AI", template: "%s · MarketMind AI" },
  description: "Market data, scanner and research with sourced, timestamped data.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      <body className="min-h-full flex flex-col font-sans text-sm">
        <header className="sticky top-0 z-10 border-b border-line bg-bg/95 backdrop-blur">
          <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
            <Link href="/" className="font-semibold tracking-tight">
              Market<span className="text-accent">Mind</span>
            </Link>
            <nav className="flex gap-4 text-muted">
              <Link href="/" className="hover:text-ink">Dashboard</Link>
              <Link href="/scanner" className="hover:text-ink">Scanner</Link>
              <Link href="/news" className="hover:text-ink">News</Link>
              <Link href="/accuracy" className="hover:text-ink">Forecasts</Link>
              <Link href="/assistant" className="hover:text-ink">Assistant</Link>
            </nav>
            <form action="/search" className="ml-auto w-full sm:w-64">
              <label htmlFor="q" className="sr-only">Search symbol</label>
              <input
                id="q"
                name="q"
                placeholder="Search symbol, e.g. AAPL"
                autoComplete="off"
                pattern="[A-Za-z0-9.\-]{1,10}"
                title="Ticker symbol, up to 10 letters, digits, . or -"
                className="w-full rounded border border-line bg-panel px-3 py-1.5 placeholder:text-muted focus:border-accent focus:outline-none"
              />
            </form>
          </div>
        </header>
        <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6">{children}</main>
        <footer className="border-t border-line px-4 py-4 text-center text-xs text-muted">
          End-of-day US market data. For research only, not investment advice. Charts by TradingView Lightweight Charts.
        </footer>
      </body>
    </html>
  );
}
