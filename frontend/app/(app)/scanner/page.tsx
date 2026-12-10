import type { Metadata } from "next";
import { Suspense } from "react";
import { COLUMNS, Notice, Panel, ScanTable } from "@/components/ui";
import { Lists } from "@/components/Insights";
import { api, type Scan, type StarterLists } from "@/lib/api";
import { sessionDate } from "@/lib/format";
import { MARKETS, marketOf, withMarket } from "@/lib/market";

export const metadata: Metadata = { title: "Scanner" };

// form field -> label; names match the backend's query parameters
const FILTERS = [
  ["min_price", "Min price"], ["max_price", "Max price"],
  ["min_volume", "Min volume"], ["min_avg_volume", "Min avg volume (20d)"],
  ["min_relative_volume", "Min relative volume"],
  ["min_rsi", "Min RSI"], ["max_rsi", "Max RSI"],
  ["min_change_pct", "Min change %"], ["max_change_pct", "Max change %"],
] as const;
const PASS_THROUGH = ["market", "signal", "sort", "order", "limit", "include_stale", ...FILTERS.map(([k]) => k)];

type SP = Record<string, string | string[] | undefined>;

export default function ScannerPage({ searchParams }: PageProps<"/scanner">) {
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Starter lists</h1>
        <p className="text-muted">Ready-made lists to start exploring, each with how it was picked. The full scanner with filters is below.</p>
      </div>
      <Suspense fallback={<div className="h-48 rounded-md bg-panel" />}>
        <StarterListsSection searchParams={searchParams} />
      </Suspense>
      <h2 className="pt-2 text-xl font-semibold">Stock scanner</h2>
      <Suspense fallback={<p className="text-muted">Loading…</p>}>
        <Scanner searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function StarterListsSection({ searchParams }: { searchParams: Promise<SP> }) {
  const market = marketOf(await searchParams);
  const res = await api<StarterLists>(`/api/v1/lists?market=${market}`);
  return res.ok ? <Lists l={res.data} market={market} /> : <Notice>{res.error}</Notice>;
}

async function Scanner({ searchParams }: { searchParams: Promise<SP> }) {
  const sp = await searchParams;
  const params = new URLSearchParams();
  for (const k of PASS_THROUGH) {
    const v = sp[k];
    if (typeof v === "string" && v !== "") params.set(k, v);
  }
  if (!params.has("limit")) params.set("limit", "100");
  const market = marketOf(sp);

  const [signals, scan] = await Promise.all([
    api<Record<string, string>>("/api/v1/scanner/signals"),
    api<Scan>(`/api/v1/scanner?${params}`),
  ]);

  const sortHref = (key: string) => {
    const next = new URLSearchParams(params);
    next.set("order", params.get("sort") === key && params.get("order") !== "asc" ? "asc" : "desc");
    next.set("sort", key);
    return `/scanner?${next}`;
  };
  const sortKey = params.get("sort");

  return (
    <div className="grid gap-4 lg:grid-cols-[260px_1fr]">
      <form className="space-y-3 rounded-md border border-line bg-panel p-3 self-start">
        {market !== "US" && <input type="hidden" name="market" value={market} />}
        <p className="text-xs text-muted">Market: <span className="text-ink">{MARKETS[market]}</span></p>
        <Field label="Signal" htmlFor="signal">
          <select id="signal" name="signal" defaultValue={params.get("signal") ?? ""} className={inputClass}>
            <option value="">Any (no signal)</option>
            {signals.ok && Object.keys(signals.data).map((s) => <option key={s} value={s}>{s.replaceAll("_", " ")}</option>)}
          </select>
        </Field>
        <div className="grid grid-cols-2 gap-2">
          {FILTERS.map(([name, label]) => (
            <Field key={name} label={label} htmlFor={name}>
              <input id={name} name={name} type="number" step="any" defaultValue={params.get(name) ?? ""} className={inputClass} />
            </Field>
          ))}
        </div>
        <label className="flex items-center gap-2 text-muted">
          <input type="checkbox" name="include_stale" value="true" defaultChecked={params.get("include_stale") === "true"} />
          Include stocks with out-of-date data
        </label>
        <div className="flex gap-2">
          <button type="submit" className="flex-1 rounded bg-accent px-3 py-1.5 font-medium text-on-accent hover:bg-accent/90">Scan</button>
          <a href={withMarket("/scanner", market)} className="rounded border border-line px-3 py-1.5 text-muted hover:text-ink">Reset</a>
        </div>
      </form>

      <div className="min-w-0 space-y-3">
        {!scan.ok ? (
          <Notice>{scan.error}</Notice>
        ) : (
          <>
            {scan.data.calendar_warning && <Notice kind="warn">{scan.data.calendar_warning}</Notice>}
            {scan.data.signal_description && <Notice kind="info">{scan.data.signal_description}</Notice>}
            <Panel
              title={`${scan.data.matches} match${scan.data.matches === 1 ? "" : "es"}`}
              right={<span className="text-xs text-muted">Session {scan.data.expected_session ? sessionDate(scan.data.expected_session) : "unknown"} · {scan.data.symbols_scanned} {scan.data.symbols_scanned === 1 ? "stock" : "stocks"} scanned</span>}
            >
              <ScanTable
                rows={scan.data.results}
                columns={Object.values(COLUMNS)}
                sortHref={sortHref}
                market={market}
                activeSort={sortKey ? { key: sortKey, order: params.get("order") === "asc" ? "asc" : "desc" } : undefined}
              />
            </Panel>
            {scan.data.stale_symbols.length > 0 && (
              <p className="text-xs text-muted">
                Out-of-date data{params.get("include_stale") === "true" ? " (included)" : ", excluded"}: {scan.data.stale_symbols.join(", ")}
              </p>
            )}
          </>
        )}
      </div>
    </div>
  );
}

const inputClass = "w-full rounded border border-line bg-raised px-2 py-1 focus:border-accent focus:outline-none";

function Field({ label, htmlFor, children }: { label: string; htmlFor: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1">
      <label htmlFor={htmlFor} className="block text-xs text-muted">{label}</label>
      {children}
    </div>
  );
}
