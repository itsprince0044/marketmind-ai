import { Titled } from "@/components/Hint";
import Link from "next/link";

export function Panel({ title, right, children }: { title: string; right?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="rounded-md border border-line bg-panel">
      <header className="flex items-center justify-between gap-2 border-b border-line px-3 py-2">
        <Titled title={title} className="text-xs font-medium uppercase tracking-wider text-muted" />
        {right}
      </header>
      {children}
    </section>
  );
}

export function Notice({ kind = "error", children }: { kind?: "error" | "warn" | "info"; children: React.ReactNode }) {
  const styles = {
    error: "border-down/40 bg-down/10",
    warn: "border-accent/40 bg-accent/10",
    info: "border-line bg-raised text-muted",
  }[kind];
  return <div role={kind === "info" ? undefined : "alert"} className={`rounded-md border px-3 py-2 ${styles}`}>{children}</div>;
}
