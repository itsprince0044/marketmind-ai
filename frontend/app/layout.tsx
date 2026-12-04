import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: { default: "MarketMind AI", template: "%s · MarketMind AI" },
  description: "The market, as it is: real prices, sourced news and honest odds for US, UK and Indian stocks.",
};

// Runs before first paint, so a dark-mode visitor never sees a flash of the light theme. Light is the default.
const THEME_SCRIPT = `document.documentElement.dataset.theme=(document.cookie.match(/(?:^|; )mm_theme=(dark|light)/)||[])[1]||"light"`;

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" data-theme="light" suppressHydrationWarning
      className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body className="min-h-full flex flex-col font-sans text-sm">{children}</body>
    </html>
  );
}
