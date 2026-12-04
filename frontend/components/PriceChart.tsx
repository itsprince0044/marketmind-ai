"use client";

import { CandlestickSeries, ColorType, createChart, HistogramSeries, LineSeries, type UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef, useState } from "react";
import type { Bar } from "@/lib/api";

const SMA = { sma20: "#4f8fe0", sma200: "#a77de0" }; // SMA 50 uses the theme's gold

/** Canvas charts can't use CSS classes: read the theme tokens, and re-read when <html data-theme> changes. */
function useThemeColors() {
  const [theme, setTheme] = useState<string | undefined>();
  useEffect(() => {
    const html = document.documentElement;
    const read = () => setTheme(html.dataset.theme ?? "light");
    read();
    const obs = new MutationObserver(read);
    obs.observe(html, { attributes: true, attributeFilter: ["data-theme"] });
    return () => obs.disconnect();
  }, []);
  if (!theme) return null;
  const css = getComputedStyle(document.documentElement);
  const v = (name: string) => css.getPropertyValue(name).trim();
  return { up: v("--up"), down: v("--down"), grid: v("--grid"), text: v("--muted"), sma50: v("--brand"), ...SMA, theme };
}

const time = (d: string) => (Date.parse(`${d}T00:00:00Z`) / 1000) as UTCTimestamp;

export default function PriceChart({ bars }: { bars: Bar[] }) {
  const ref = useRef<HTMLDivElement>(null);
  const C = useThemeColors();

  useEffect(() => {
    if (!ref.current || !C) return;
    const chart = createChart(ref.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: C.text, fontFamily: "var(--font-geist-mono)" },
      grid: { vertLines: { color: C.grid }, horzLines: { color: C.grid } },
      rightPriceScale: { borderColor: C.grid },
      timeScale: { borderColor: C.grid },
      // mouse wheel scrolls the page, not the chart; drag to pan, range buttons to zoom
      handleScroll: { mouseWheel: false },
      handleScale: { mouseWheel: false },
    });

    chart.addSeries(CandlestickSeries, {
      upColor: C.up, downColor: C.down, borderVisible: false, wickUpColor: C.up, wickDownColor: C.down,
    }).setData(bars.map((b) => ({ time: time(b.date), open: b.open, high: b.high, low: b.low, close: b.close })));

    for (const [key, color] of [["sma_20", C.sma20], ["sma_50", C.sma50], ["sma_200", C.sma200]] as const) {
      chart.addSeries(LineSeries, { color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false })
        .setData(bars.filter((b) => b[key] != null).map((b) => ({ time: time(b.date), value: b[key] as number })));
    }

    chart.addSeries(HistogramSeries, { priceFormat: { type: "volume" }, priceLineVisible: false }, 1)
      .setData(bars.map((b) => ({ time: time(b.date), value: b.volume, color: (b.change ?? 0) >= 0 ? `${C.up}80` : `${C.down}80` })));
    chart.panes()[1]?.setStretchFactor(0.25);

    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [bars, C?.theme]); // eslint-disable-line react-hooks/exhaustive-deps -- C changes only with the theme

  return (
    <div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 px-3 pt-2 text-xs text-muted">
        <Legend color={SMA.sma20} label="SMA 20" />
        <Legend color="var(--brand)" label="SMA 50" />
        <Legend color={SMA.sma200} label="SMA 200" />
        <span className="ml-auto whitespace-nowrap">Lower pane: volume</span>
      </div>
      <div ref={ref} className="h-[420px] w-full" role="img" aria-label="Daily candlestick price chart with moving averages and volume" />
    </div>
  );
}

function Legend({ color, label }: { color: string; label: string }) {
  return (
    <span className="flex items-center gap-1.5 whitespace-nowrap">
      <span className="h-0.5 w-3" style={{ background: color }} aria-hidden />
      {label}
    </span>
  );
}
