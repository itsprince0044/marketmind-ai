"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const NAV = [["/", "Predictions"], ["/factors", "Factors"], ["/accuracy", "Track record"], ["/mystocks", "My stocks"], ["/paper", "Paper portfolio"], ["/terms", "Words"]];

export function MainNav() {
  const path = usePathname();
  return (
    <nav className="flex flex-wrap gap-x-4 gap-y-1 text-muted">
      {NAV.map(([href, label]) => (
        <Link key={href} href={href} aria-current={path === href ? "page" : undefined}
          className={`hover:text-ink ${path === href ? "text-ink" : ""}`}>{label}</Link>
      ))}
    </nav>
  );
}
