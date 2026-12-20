/** Mind, MarketMind's guide: a small gold orb that floats, blinks and looks around. Its glow and smile follow the
 * prediction it is explaining (green leaning up, gold unsure, red leaning down); while thinking, sparks orbit it. */
export type Mood = "up" | "mixed" | "down";

const GLOW: Record<Mood, string> = { up: "var(--up)", mixed: "var(--brand)", down: "var(--down)" };

export function Mind({ size = 72, mood = "mixed", thinking = false }: { size?: number; mood?: Mood; thinking?: boolean }) {
  return (
    <svg viewBox="0 0 100 100" width={size} height={size} role="img"
      aria-label={thinking ? "Mind is thinking" : "Mind, MarketMind's guide"}
      className={`shrink-0 overflow-visible ${thinking ? "mind-thinking" : ""}`}>
      <defs>
        <radialGradient id="mind-skin" cx="38%" cy="32%" r="75%">
          <stop offset="0%" stopColor="#fff3cf" />
          <stop offset="45%" stopColor="var(--brand)" />
          <stop offset="100%" stopColor="#6e4b0a" />
        </radialGradient>
      </defs>
      <circle className="mind-glow" cx="50" cy="52" r="40" fill={GLOW[mood]} opacity="0.45" />
      <g className="mind-body">
        <path d="M50 14 C72 14 86 30 86 52 C86 74 70 88 50 88 C30 88 14 74 14 52 C14 30 28 14 50 14 Z" fill="url(#mind-skin)" />
        {/* a tiny rising chart line on its forehead: the MarketMind mark */}
        <path d="M33 34 L42 29 L50 32 L62 24" fill="none" stroke="#fff8e6" strokeOpacity="0.7" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
        <g className="mind-eye">
          <ellipse cx="38" cy="52" rx="8" ry="10" fill="#fffdf8" />
          <ellipse cx="62" cy="52" rx="8" ry="10" fill="#fffdf8" />
        </g>
        <g className="mind-pupils">
          <circle cx="39" cy="54" r="4.2" fill="#14161b" />
          <circle cx="63" cy="54" r="4.2" fill="#14161b" />
          <circle cx="40.5" cy="52.3" r="1.3" fill="#fff" />
          <circle cx="64.5" cy="52.3" r="1.3" fill="#fff" />
        </g>
        <path d={mood === "down" ? "M43 73 Q50 69 57 73" : mood === "up" ? "M42 70 Q50 77 58 70" : "M43 72 Q50 74 57 72"}
          fill="none" stroke="#3b2805" strokeWidth="2.5" strokeLinecap="round" />
      </g>
      {thinking && (
        <g className="mind-orbit">
          <circle cx="50" cy="4" r="3.5" fill="var(--brand)" />
          <circle cx="94" cy="58" r="2.5" fill="var(--accent)" />
          <circle cx="12" cy="76" r="2" fill="var(--brand)" />
        </g>
      )}
    </svg>
  );
}

export const moodOfChance = (p: number): Mood => (p >= 0.52 ? "up" : p <= 0.48 ? "down" : "mixed");

/** Mind explaining something in plain words. No AI: every sentence is written from the numbers on the page. */
export function MindSays({ mood = "mixed", children }: { mood?: Mood; children: React.ReactNode }) {
  return (
    <section className="flex items-start gap-3" aria-label="Mind explains">
      <Mind size={64} mood={mood} />
      <div className="relative min-w-0 flex-1 rounded-lg border border-accent/40 bg-panel px-4 py-3 text-[15px] leading-relaxed
        before:absolute before:-left-2 before:top-6 before:h-3 before:w-3 before:rotate-45 before:border-b before:border-l before:border-accent/40 before:bg-panel">
        <p className="mb-1 text-xs font-medium uppercase tracking-wide text-accent">Mind explains</p>
        <div className="space-y-2">{children}</div>
      </div>
    </section>
  );
}
