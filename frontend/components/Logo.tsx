/**
 * MarketMind mark: an M drawn as a price line. Three solid strokes are real, sourced history; the fourth stroke
 * is a fan, the forecast shown as a range (never a single guess). The dot is "now", the last known price.
 */
export function LogoMark({ size = 24 }: { size?: number }) {
  return (
    <svg viewBox="0 0 32 32" width={size} height={size} aria-hidden="true" className="shrink-0">
      <rect x="0.5" y="0.5" width="31" height="31" rx="7" className="fill-panel stroke-line" />
      <polygon points="21,8 27,15.5 27,26" className="fill-brand" style={{ fillOpacity: "var(--fan)" }} />
      <polyline points="5,23 10.5,8 16,18 21,8" fill="none" className="stroke-brand" strokeWidth={2.8}
        strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="21" cy="8" r="2.2" className="fill-ink" />
    </svg>
  );
}
