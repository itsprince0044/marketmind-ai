"use client";

import { useSyncExternalStore } from "react";

const fmt = (iso: string, timeZone?: string) =>
  new Date(iso).toLocaleString("en-US", { weekday: "short", hour: "numeric", minute: "2-digit", timeZone });

const never = () => () => {};

/** A time in the visitor's own time zone (the server only knows New York time, so it renders that first). */
export function LocalTime({ iso }: { iso: string }) {
  const text = useSyncExternalStore(never, () => fmt(iso), () => `${fmt(iso, "America/New_York")} New York time`);
  return <span suppressHydrationWarning>{text}</span>;
}
