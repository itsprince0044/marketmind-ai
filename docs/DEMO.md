# MarketMind demo: run sheet

About 10 minutes. Sign in as the **Client demo account** (email and password are in `ADMIN-TEST-LOGIN.txt`, which git ignores). Don't use the admin login.

## Before the demo (5 min)

1. Start Docker Desktop. Run `docker compose ps`; all four services (db, api, scheduler, web) should say "Up".
2. Open http://localhost:3000 and sign in. The predictions page should name the next trading day.
3. Plug the laptop in and turn off sleep. Zoom the browser to about 110% for a projector.

## The story in one line

> "MarketMind predicts one thing: will each US stock end the day higher? It shows every factor behind each prediction, and how often it has really been right, even when the answer is 'about a coin flip'."

## Walkthrough

| # | Page | Show | Say |
|---|------|------|-----|
| 1 | **Predictions** | Market mood (trend, bumpiness, VIX, careful mode), then "Most likely to rise / fall", the three switches | "Three kinds of prediction: open → close, overnight, and a 5-day swing, each with its own record. Careful mode says when the market itself is risky." |
| 2 | **A stock** (click the top one) | The big chance, the three boxes, then "Why: every factor the model weighed" | "Every number the model looked at, grouped by the reason prices move, and which way it pushed today." |
| 3 | same page | "What each model says" (disagreement), "Risk, the honest way", price tags | "Four models and a team vote. When they disagree, the page says so. Kelly sizing shows the edge is too small to bet on." |
| 4 | **Factors** | The 25 factors in four groups, and the test results | "We only keep a factor if leaving it out makes predictions worse by more than luck." |
| 5 | **Track record** | The verdict, year by year (2020 crash, 2022 bear market), real predictions checked day by day | The honesty moment (below). |
| 6 | **Paper portfolio** | $100,000 following the model's own picks, with costs, every trade listed | "If it worked, the money would grow. Trading costs alone eat about a fifth a year." |
| 7 | **Words** | The glossary | "Every term on the site, in plain words." |

## The honesty moment: say it, don't hide it

- Tested on 500 S&P 500 stocks over about 16 years of days it never saw, the best model is right about **52%** of the time on close → next close and **51%** on open → close. Always guessing "up" scores about the same.
- So a 55% is a slight lean, never a sure thing. MarketMind is a learning tool, not a stock picker or investment advice.

## Likely questions

- **"How much should I buy?"** We don't say. That depends on your money and your risk, and the model isn't better than a guess. The pretend $1,000 range shows how much a normal day can move.
- **"Is it live data?"** It uses end-of-day prices. Predictions are made each night after the US close, before the next open.
- **"Can I use it on my phone?"** Yes, the layout works on phones.

## If something goes wrong

- **A page is blank or slow:** run `docker compose restart web api`, wait 20 seconds and reload.
- **No predictions shown:** they are made by the scheduler after each US close. Check `docker compose logs scheduler`.
