// Decorative landing-page background: two rising price-style lines with a green light running along each.
// The shapes are illustrative (seeded noise on an upward trend), not market data, so the SVG is aria-hidden.

const W = 1200;
const H = 600;

function series(seed: number, n: number, from: number, to: number, wobble: number): [number, number][] {
  let s = seed;
  const rand = () => ((s = (s * 16807) % 2147483647) / 2147483647); // tiny deterministic PRNG: same shape every render
  return Array.from({ length: n }, (_, i) => {
    const t = i / (n - 1);
    const dip = i % 7 === 4 ? wobble * 0.9 : 0; // the odd pullback, like a real chart
    return [Math.round(-20 + t * (W + 40)), Math.round(from + (to - from) * t + (rand() - 0.5) * wobble + dip)];
  });
}

const toPath = (pts: [number, number][]) => pts.map(([x, y], i) => `${i ? "L" : "M"}${x},${y}`).join(" ");

const LINES = [
  { d: toPath(series(7, 30, 570, 70, 80)), width: 2.5, opacity: 0.95, dur: "9s", begin: "2.8s" },
  { d: toPath(series(41, 24, 595, 250, 60)), width: 1.8, opacity: 0.55, dur: "12s", begin: "4.2s" },
];

/** Fills the first screen; on narrow screens the right (steepest, rising) end stays in view. */
export function RisingChart() {
  return (
    <svg aria-hidden="true" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="xMaxYMax slice"
      className="pointer-events-none absolute inset-x-0 top-0 h-[100svh] w-full opacity-40 sm:opacity-80 [mask-image:linear-gradient(to_top,black_70%,transparent)]">
      <defs>
        <linearGradient id="mm-area" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" style={{ stopColor: "var(--up)", stopOpacity: 0.28 }} />
          <stop offset="1" style={{ stopColor: "var(--up)", stopOpacity: 0 }} />
        </linearGradient>
        <filter id="mm-glow" x="-50%" y="-50%" width="200%" height="200%">
          <feGaussianBlur stdDeviation="5" result="blur" />
          <feMerge><feMergeNode in="blur" /><feMergeNode in="SourceGraphic" /></feMerge>
        </filter>
      </defs>

      {LINES.map((l, i) => (
        <g key={i} opacity={l.opacity}>
          <path d={`${l.d} L${W + 20},${H} L-20,${H} Z`} fill="url(#mm-area)" className="mm-rise" style={{ animationDelay: `${0.6 + i * 0.4}s` }} />
          <path d={l.d} pathLength={100} fill="none" strokeWidth={l.width} strokeLinejoin="round"
            className="mm-trace stroke-up" style={{ animationDelay: `${0.3 + i * 0.6}s` }} />
          {/* the green light: a short glowing streak plus a dot, moving together along the line */}
          <g className="mm-runner" filter="url(#mm-glow)">
            <path d={l.d} pathLength={100} fill="none" strokeWidth={l.width + 2.5} strokeLinecap="round"
              strokeDasharray="7 200" strokeDashoffset="7" className="stroke-up">
              <animate attributeName="stroke-dashoffset" from="7" to="-93" dur={l.dur} begin={l.begin} repeatCount="indefinite" />
            </path>
            <circle r={l.width + 2.8} className="fill-up" opacity="0">
              <set attributeName="opacity" to="1" begin={l.begin} />
              <animateMotion path={l.d} dur={l.dur} begin={l.begin} repeatCount="indefinite" />
            </circle>
          </g>
        </g>
      ))}
    </svg>
  );
}
