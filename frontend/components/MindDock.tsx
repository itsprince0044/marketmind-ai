"use client";

import { useState } from "react";
import { Mind, type Mood } from "@/components/Mind";

/** Mind as a small orb at the side of the page: tap it to read what it has to say about this page. */
export function MindDock({ mood = "mixed", children }: { mood?: Mood; children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="fixed bottom-4 right-4 z-40 flex flex-col items-end gap-2">
      {open && (
        <section id="mind-panel" aria-label="Mind explains"
          className="max-h-[70vh] w-[min(24rem,calc(100vw-2rem))] overflow-y-auto rounded-lg border border-accent/40 bg-panel px-4 py-3 text-[15px] leading-relaxed shadow-lg">
          <div className="mb-1 flex items-center justify-between">
            <p className="text-xs font-medium uppercase tracking-wide text-accent">Mind explains</p>
            <button type="button" onClick={() => setOpen(false)} className="text-muted hover:text-ink" aria-label="Close Mind">✕</button>
          </div>
          <div className="space-y-2">{children}</div>
        </section>
      )}
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} aria-controls="mind-panel"
        className="rounded-full border border-accent/40 bg-panel p-1 shadow-lg transition hover:scale-105"
        title={open ? "Close Mind" : "Ask Mind what this page means"}>
        <Mind size={56} mood={mood} />
      </button>
    </div>
  );
}
