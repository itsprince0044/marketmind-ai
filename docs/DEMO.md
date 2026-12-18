# MarketMind client demo — run sheet

About 15 minutes. Sign in as the **Client demo account** (email and password are in `ADMIN-TEST-LOGIN.txt`, which git ignores). Don't use the admin login.

## Before the client arrives (5 min)

1. Start Docker Desktop. Run `docker compose ps`; all four services (db, api, scheduler, web) should say "Up".
2. Open http://localhost:3000. The dashboard date should be the last trading day.
3. Sign in to the demo account. Check the menu shows a **Watchlist** badge.
4. Plug the laptop in and turn off sleep. Close other apps. Zoom the browser to about 110% for a projector.

## The story in one line

> "Most stock apps tell you what to buy. MarketMind tells beginners **what** is happening, **how** to practise, and **when** to pay attention, and it shows its own track record, including when it's wrong."

## Walkthrough

| # | Page | Show | Say |
|---|------|------|-----|
| 1 | **Dashboard** | Ticker tape, market mood, market map, weekly outlook | "Everything has a date and a source. Hover any section title for what it means." |
| 2 | **Stock: MU** (search "Micron") | "Today in plain words", why it moved (headline links), price chart with the forecast range | "This is plain English for a first-timer. The links are the actual news that day." |
| 3 | same page, scroll | Company health, key statistics with explainers | "Real SEC filings, checked against simple rules: profit, growth, cash, debt." |
| 4 | **Watchlist** | 6 stocks, 3 alerts (AAPL big drop, AAPL outside its range, MU earnings coming up) | "This is the *when*: it tells you before earnings and when something unusual happens. There's an optional daily email too." |
| 5 | **Practice** | $10,000 pretend money, AAPL/NVDA/KO positions, what the models said at each trade | "This is the *how*: learn with real prices and no real money." |
| 6 | **Mind** | Ask: *"What happened to Micron on the last trading day, in plain words?"* | "It answers only from MarketMind's stored data and lists every tool it used." |
| 7 | **Accuracy** | Backtest numbers | The honesty moment (below). |
| 8 | Market switcher | UK, then India | "Same views for London and Mumbai (98 UK and 50 Indian listings, index funds included)." |

## The honesty moment: say it, don't hide it

- Day-ahead direction is right **52.5%** of the time. Always guessing "up" scores **52.6%**. Nobody can reliably predict one day ahead, and we show that openly.
- The value is in the **ranges** (90% ranges held 88% of the time), plain-English explanations, alerts and safe practice.
- MarketMind is an education and research tool, not a stock picker or investment advice.

## Likely questions

- **"Is it live data?"** It uses end-of-day prices, updated every hour after the markets close. It isn't tick-by-tick.
- **"Can I use it on my phone?"** The layout works on phones; it's hosted on this laptop for now.
- **"When can my users sign up?"** It needs hosting, licensed market data, and terms and privacy pages first. That's roughly a week of work plus a data-provider decision.

## If something goes wrong

- **Mind says "free-tier limit reached":** move on and show the Accuracy page. Gemini's free plan has a daily limit, so don't hand the keyboard to the audience for chat.
- **A page is blank or slow:** run `docker compose restart web api`, wait 20 seconds and reload.
- **To start the practice account fresh:** use the Reset button on the Practice page.
