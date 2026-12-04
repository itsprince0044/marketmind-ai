/** The logo, animated: history is drawn, "now" appears, then the future unfolds as a range and keeps breathing. */
export function HeroMark({ size = 72 }: { size?: number }) {
  return (
    <svg viewBox="0 0 32 32" width={size} height={size} aria-hidden="true" className="shrink-0 overflow-visible">
      <rect x="0.5" y="0.5" width="31" height="31" rx="7" className="fill-panel stroke-line" strokeWidth={0.5} />
      <polygon points="21,8 27,15.5 27,26" className="mm-fan fill-brand" style={{ fillOpacity: "var(--fan)" }} />
      <polyline points="5,23 10.5,8 16,18 21,8" pathLength={100} fill="none" className="mm-line stroke-brand" strokeWidth={2.8}
        strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="21" cy="8" r="2.2" className="mm-ring fill-none stroke-brand" strokeWidth={0.6} />
      <circle cx="21" cy="8" r="2.2" className="mm-dot fill-ink" />
    </svg>
  );
}
