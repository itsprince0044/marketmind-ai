"use client";

import { AreaSeries, ColorType, createChart, LineSeries, LineStyle, type UTCTimestamp } from "lightweight-charts";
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
  return { up: v("--up"), down: v("--down"), accent: v("--accent"), grid: v("--grid"), text: v("--muted"), theme };
}

const time = (d: string) => (Date.parse(`${d}T00:00:00Z`) / 1000) as UTCTimestamp;

const LEVEL_DAYS = 60; // about three months of trading days
/** Support and resistance the simplest way: the lowest and highest price of the last three months. */
const levels = (bars: Bar[]) => {
  const last = bars.slice(-LEVEL_DAYS);
  return last.length ? { support: Math.min(...last.map((b) => b.low)), resistance: Math.max(...last.map((b) => b.high)) } : null;
};

/** ahead: forecast price ranges, nearest first; drawn as a widening band from the last close. */
export default function PriceChart({ bars, ahead }: { bars: Bar[]; ahead: { date: string; low: number; high: number }[] }) {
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
    const price = chart.addSeries(AreaSeries, {
      lineColor: line, topColor: `${line}40`, bottomColor: `${line}00`, lineWidth: 2, priceLineVisible: false,
    });
    price.setData(bars.map((b) => ({ time: time(b.date), value: b.close })));

    const plain = { priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false } as const;
    for (const [key, color, style] of [["sma_50", C.accent, LineStyle.Solid], ["sma_200", C.text, LineStyle.Solid]] as const) {
      chart.addSeries(LineSeries, { ...plain, color, lineWidth: 1, lineStyle: style })
        .setData(bars.flatMap((b) => (b[key] == null ? [] : [{ time: time(b.date), value: b[key] }])));
    }
    const lv = levels(bars);
    if (lv) {
      price.createPriceLine({ price: lv.resistance, color: C.down, lineWidth: 1, lineStyle: LineStyle.Dotted, title: "resistance" });
      price.createPriceLine({ price: lv.support, color: C.up, lineWidth: 1, lineStyle: LineStyle.Dotted, title: "support" });
    }
    const end = bars[bars.length - 1];
    const future = end ? ahead.filter((a) => a.date > end.date) : [];
    if (future.length) {
      for (const side of ["low", "high"] as const) {
        chart.addSeries(LineSeries, { ...plain, color: C.accent, lineWidth: 2, lineStyle: LineStyle.Dashed })
          .setData([{ time: time(end.date), value: end.close }, ...future.map((a) => ({ time: time(a.date), value: a[side] }))]);
      }
    }

    // open on the last few months, so the range ahead is big enough to read; drag back for the full year
    chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, bars.length - 90), to: bars.length + future.length + 4 });
    return () => chart.remove();
  }, [bars, ahead, C?.theme]); // eslint-disable-line react-hooks/exhaustive-deps -- C changes only with the theme

  return (
    <div>
      <p className="px-3 pt-2 text-xs text-muted">
        Closing prices; drag to see the full year. Gold line: 50-day average. Grey line: 200-day average.
        Dotted: resistance and support, the highest and lowest price of the last 3 months.
        {ahead.length > 0 && " Dashed: our expected range over the next 5 trading days (about 9 times in 10 the price ends inside it)."}
      </p>
      <div ref={ref} className="h-[320px] w-full" role="img" aria-label="Line chart of the last year of closing prices with its averages, support, resistance and the expected range ahead" />
    </div>
  );
}
