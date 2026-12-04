import type { Metadata } from "next";
import { Assistant } from "@/components/Assistant";

export const metadata: Metadata = { title: "Research assistant" };

export default function AssistantPage() {
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Research assistant</h1>
        <p className="text-muted">
          Claude answers from MarketMind&apos;s own stored data: end-of-day prices, indicators, SEC filings and model
          forecasts. Every tool it used is listed with the time the data was read. Each question uses Anthropic API
          tokens.
        </p>
      </div>
      <Assistant />
    </div>
  );
}
