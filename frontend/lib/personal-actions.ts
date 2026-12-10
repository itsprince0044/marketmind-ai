"use server";

// Watchlist and practice changes, as plain form posts: work without client JavaScript, and a reload never repeats them.
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { api } from "@/lib/api";

const JSON_HEADERS = { "Content-Type": "application/json" };

/** Only same-site paths, so a crafted form can't send the user elsewhere. */
function back(form: FormData, error?: string): never {
  const raw = String(form.get("back") ?? "/");
  const url = new URL(raw.startsWith("/") && !raw.startsWith("//") ? raw : "/", "http://x");
  url.searchParams.delete("error");
  if (error) url.searchParams.set("error", error.slice(0, 200));
  redirect(url.pathname + url.search);
}

const field = (form: FormData, k: string) => String(form.get(k) ?? "").trim();

export async function toggleWatch(form: FormData) {
  const [symbol, market] = [field(form, "symbol"), field(form, "market") || "US"];
  const res = field(form, "watching") === "1"
    ? await api(`/api/v1/watchlist/${market}/${encodeURIComponent(symbol)}`, { method: "DELETE" })
    : await api("/api/v1/watchlist", { method: "POST", headers: JSON_HEADERS, body: JSON.stringify({ symbol, market }) });
  revalidatePath("/", "layout");
  back(form, res.ok ? undefined : res.error);
}

export async function practiceTrade(form: FormData) {
  const side = field(form, "side");
  const amount = Number(field(form, "amount"));
  const shares = field(form, "shares");
  const body: Record<string, unknown> = { symbol: field(form, "symbol").toUpperCase(), market: field(form, "market") || "US", side };
  if (side === "buy") {
    if (!(amount > 0)) back(form, "Enter how much pretend money to put in.");
    body.amount = amount;
  } else if (shares) body.shares = Number(shares);
  const res = await api("/api/v1/practice/trade", { method: "POST", headers: JSON_HEADERS, body: JSON.stringify(body) });
  revalidatePath("/", "layout");
  back(form, res.ok ? undefined : res.error);
}

export async function practiceReset(form: FormData) {
  const res = await api("/api/v1/practice/reset", { method: "POST", headers: JSON_HEADERS,
    body: JSON.stringify({ market: field(form, "market") || "US" }) });
  revalidatePath("/", "layout");
  back(form, res.ok ? undefined : res.error);
}

export async function setEmailAlerts(form: FormData) {
  const res = await api("/api/v1/me/email-alerts", { method: "PUT", headers: JSON_HEADERS,
    body: JSON.stringify({ enabled: field(form, "enabled") === "1" }) });
  revalidatePath("/watchlist");
  back(form, res.ok ? undefined : res.error);
}
