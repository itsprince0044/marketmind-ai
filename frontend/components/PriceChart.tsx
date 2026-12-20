"use client";

import { AreaSeries, ColorType, createChart, type UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef, useState } from "react";
import type { Bar } from "@/lib/api";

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
  return { up: v("--up"), down: v("--down"), grid: v("--grid"), text: v("--muted"), theme };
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

    // one plain line of closing prices: green if the year ended higher than it started, red if lower
    const rose = bars.length > 1 && bars[bars.length - 1].close >= bars[0].close;
    const line = rose ? C.up : C.down;
    chart.addSeries(AreaSeries, {
      lineColor: line, topColor: `${line}40`, bottomColor: `${line}00`, lineWidth: 2, priceLineVisible: false,
    }).setData(bars.map((b) => ({ time: time(b.date), value: b.close })));

    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [bars, C?.theme]); // eslint-disable-line react-hooks/exhaustive-deps -- C changes only with the theme

  return (
    <div>
      <p className="px-3 pt-2 text-xs text-muted">
        The closing price on each trading day of the last year. Hover to see a day; drag to move along.
      </p>
      <div ref={ref} className="h-[320px] w-full" role="img" aria-label="Line chart of the daily closing price over the last year" />
    </div>
  );
}
