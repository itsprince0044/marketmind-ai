import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { LogoMark } from "@/components/Logo";
import { api } from "@/lib/api";

export const metadata: Metadata = { title: "Stop emails" };

// The link in each email lands here; the button does the POST, so mail-app link scanners can't unsubscribe anyone.
async function stop(form: FormData) {
  "use server";
  const token = String(form.get("token") ?? "");
  const res = await api("/api/v1/email/unsubscribe", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token }) });
  redirect(`/unsubscribe?done=${res.ok ? "1" : "0"}`);
}

type SP = Promise<Record<string, string | string[] | undefined>>;

export default function Unsubscribe({ searchParams }: { searchParams: SP }) {
  return <Suspense fallback={<main className="flex-1" />}><Body searchParams={searchParams} /></Suspense>;
}

async function Body({ searchParams }: { searchParams: SP }) {
  const sp = await searchParams;
  const token = typeof sp.token === "string" ? sp.token : "";
  const done = sp.done;
  return (
    <main className="mx-auto flex max-w-md flex-1 flex-col items-center justify-center gap-4 px-4 py-16 text-center">
      <LogoMark size={40} />
      {done === "1" ? <p className="text-lg">Done. You won&apos;t get daily MarketMind emails any more.</p>
        : done === "0" ? <p className="text-lg">That link didn&apos;t work. You can turn emails off on your Watchlist page.</p>
        : token ? (
          <form action={stop} className="space-y-3">
            <p className="text-lg">Stop the daily MarketMind watchlist email?</p>
            <input type="hidden" name="token" value={token} />
            <button className="rounded bg-accent px-4 py-2 font-medium text-bg hover:opacity-90">Yes, stop the emails</button>
          </form>
        ) : <p className="text-lg">This page needs the link from one of our emails.</p>}
    </main>
  );
}
