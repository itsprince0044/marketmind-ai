"use server";

import { revalidatePath } from "next/cache";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { api, guestStocks, GUEST_STOCKS_COOKIE, type MyStocks, signedIn } from "@/lib/api";

const SYMBOL = /^[A-Za-z0-9.-]{1,10}$/;
const MAX = 20;

// guests (no sign-in while testing) keep their list in a cookie in their own browser
async function saveGuest(list: string[]) {
  (await cookies()).set(GUEST_STOCKS_COOKIE, list.join(","), {
    httpOnly: true, secure: process.env.NODE_ENV === "production", sameSite: "lax", path: "/", maxAge: 60 * 60 * 24 * 365,
  });
}

export async function addStock(form: FormData) {
  const symbol = String(form.get("symbol") ?? "").trim().toUpperCase();
  if (!SYMBOL.test(symbol)) redirect(`/mystocks?error=${encodeURIComponent("Type a ticker like AAPL.")}`);
  const jar = await cookies();
  if (await signedIn()) {
    const res = await api<null>("/api/v1/mystocks", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ symbol }),
    });
    if (!res.ok) redirect(`/mystocks?error=${encodeURIComponent(res.error)}`);
  } else {
    const list = guestStocks(jar.get(GUEST_STOCKS_COOKIE)?.value);
    if (!list.includes(symbol)) {
      if (list.length >= MAX) redirect(`/mystocks?error=${encodeURIComponent(`You can follow up to ${MAX} stocks.`)}`);
      const res = await api<MyStocks>(`/api/v1/mystocks?symbols=${encodeURIComponent(symbol)}`);
      if (!res.ok) redirect(`/mystocks?error=${encodeURIComponent(res.error)}`);
      if (!res.data.items.length) redirect(`/mystocks?error=${encodeURIComponent(`${symbol} isn't one of the stocks MarketMind covers`)}`);
      await saveGuest([...list, symbol]);
    }
  }
  revalidatePath("/mystocks");
}

export async function removeStock(form: FormData) {
  const symbol = String(form.get("symbol") ?? "");
  if (!SYMBOL.test(symbol)) return;
  const jar = await cookies();
  if (await signedIn()) await api<null>(`/api/v1/mystocks/${encodeURIComponent(symbol)}`, { method: "DELETE" });
  else await saveGuest(guestStocks(jar.get(GUEST_STOCKS_COOKIE)?.value).filter((s) => s !== symbol));
  revalidatePath("/mystocks");
}
