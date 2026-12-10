// Decorative background for the signed-in app: a faint candlestick field and a price line that drift slowly,
// with a light running along the line. Illustrative shapes (seeded noise), not market data, so aria-hidden.

const W = 1600;
const H = 900;

function candles(seed: number, n: number) {
  let s = seed;
  const rand = () => ((s = (s * 16807) % 2147483647) / 2147483647); // deterministic: same picture every render
  let price = 560;
  return Array.from({ length: n }, (_, i) => {
    const open = price;
    price = Math.max(140, Math.min(780, price + (rand() - 0.47) * 46 - 3)); // gentle upward drift
    const close = price;
    const hi = Math.min(open, close) - rand() * 22;
    const lo = Math.max(open, close) + rand() * 22;
    return { x: 20 + i * (W / n), open, close, hi, lo, up: close < open }; // svg y grows downward
  });
}

const CANDLES = candles(11, 64);
const LINE = CANDLES.map((c, i) => `${i ? "L" : "M"}${c.x + 6},${(c.open + c.close) / 2}`).join(" ");

export function MarketBackdrop() {
  return (
    <div aria-hidden="true" className="pointer-events-none fixed inset-0 -z-10 overflow-hidden">
      <div className="mm-grid absolute inset-0" />
      <svg viewBox={`0 0 ${2 * W} ${H}`} preserveAspectRatio="xMinYMax slice"
        className="mm-drift absolute bottom-0 left-0 h-[70vh] w-[200%] [mask-image:linear-gradient(to_top,black_40%,transparent)]">
        {[0, W].map((dx) => (
          <g key={dx} transform={`translate(${dx} 0)`}>
            {CANDLES.map((c) => (
              <g key={c.x} style={{ color: c.up ? "var(--up)" : "var(--down)" }}>
                <line x1={c.x + 6} x2={c.x + 6} y1={c.hi} y2={c.lo} stroke="currentColor" strokeWidth="1.5" />
                <rect x={c.x} width="12" y={Math.min(c.open, c.close)} height={Math.max(2, Math.abs(c.close - c.open))}
                  fill="currentColor" rx="1" />
              </g>
            ))}
            <path d={LINE} fill="none" stroke="var(--accent)" strokeWidth="2" />
            <path d={LINE} fill="none" stroke="var(--accent)" strokeWidth="3" pathLength={100}
              className="mm-run" />
          </g>
        ))}
      </svg>
      <div className="mm-glow-a absolute -left-40 top-20 h-96 w-96 rounded-full bg-accent/10 blur-3xl" />
      <div className="mm-glow-b absolute -right-40 top-1/2 h-[28rem] w-[28rem] rounded-full bg-up/10 blur-3xl" />
    </div>
  );
}
