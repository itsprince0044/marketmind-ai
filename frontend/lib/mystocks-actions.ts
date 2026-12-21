"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { api } from "@/lib/api";

const SYMBOL = /^[A-Za-z0-9.-]{1,10}$/;

export async function addStock(form: FormData) {
  const symbol = String(form.get("symbol") ?? "").trim().toUpperCase();
  if (!SYMBOL.test(symbol)) redirect(`/mystocks?error=${encodeURIComponent("Type a ticker like AAPL.")}`);
  const res = await api<null>("/api/v1/mystocks", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ symbol }),
  });
  if (!res.ok) redirect(`/mystocks?error=${encodeURIComponent(res.error)}`);
  revalidatePath("/mystocks");
}

export async function removeStock(form: FormData) {
  const symbol = String(form.get("symbol") ?? "");
  if (SYMBOL.test(symbol)) await api<null>(`/api/v1/mystocks/${encodeURIComponent(symbol)}`, { method: "DELETE" });
  revalidatePath("/mystocks");
}
