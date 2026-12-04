type N = number | null | undefined;

export const num = (v: N, digits = 2) =>
  v == null ? "—" : v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });

export const pct = (v: N, digits = 2) => (v == null ? "—" : `${v > 0 ? "+" : ""}${num(v, digits)}%`);

/** 1234567 -> 1.23M */
export const compact = (v: N) =>
  v == null ? "—" : v.toLocaleString("en-US", { notation: "compact", maximumFractionDigits: 2 });

export const tone = (v: N) => (v == null || v === 0 ? "text-muted" : v > 0 ? "text-up" : "text-down");

/** ISO timestamp shown in the exchange's own timezone, e.g. "Tue, Dec 2, 09:30 AM EST" */
export const exchangeTime = (iso: string, timeZone: string) =>
  new Intl.DateTimeFormat("en-US", {
    timeZone, weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZoneName: "short",
  }).format(new Date(iso));

/** "2026-12-01" -> "Tue 1 Dec 2026" without timezone shifts */
export const sessionDate = (d: string) =>
  new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", weekday: "short", day: "numeric", month: "short", year: "numeric" })
    .format(new Date(`${d}T00:00:00Z`));

/** "5m ago", "3h ago", "2d ago" relative to render time */
export const ago = (iso: string) => {
  const m = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  return m < 60 ? `${m}m ago` : m < 48 * 60 ? `${Math.round(m / 60)}h ago` : `${Math.round(m / 1440)}d ago`;
};
