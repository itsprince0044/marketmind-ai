# MarketMind demo: run sheet

About 10 minutes. Sign in as the **Client demo account** (email and password are in `ADMIN-TEST-LOGIN.txt`, which git ignores). Don't use the admin login.

## Before the demo (5 min)

1. Start Docker Desktop. Run `docker compose ps`; all four services (db, api, scheduler, web) should say "Up".
2. Open http://localhost:3000 and sign in. The predictions page should name the next trading day.
3. Plug the laptop in and turn off sleep. Zoom the browser to about 110% for a projector.

## The story in one line

> "Nobody can reliably tell you which stock rises tomorrow. We tell you how far it could move, whether the day looks calm or wild, and what you could lose. Every forecast is saved beforehand and checked afterwards, in public."

## Walkthrough

| # | Page | Show | Say |
|---|------|------|-----|
| 1 | **Predictions** | The one-sentence briefing, then "What we can predict, and what we can't" | "We tell you our score before we tell you a forecast." |
| 1b | same page | "Calm or wild today?", and a "Results day" tag | "It says how big the move may be, not which way. We make it the night before and update it a few minutes after the open, once the opening jumps are known." |
| 2 | same page | "Leaning up", then "Find any stock": filter Bullish, sort by range | "Up or down is close to a coin flip, so we show it as a lean. The bar is how far $1,000 could move." |
| 3 | **A stock** (click one) | "What to expect": the range on $1,000, calm or wild, the trend | "Before you buy anything, this is what a normal day and a bad day look like." |
| 4 | same page | The chart: averages, support and resistance, and the dashed range ahead | "Other apps draw one line into the future. We draw the range it is likely to stay inside." |
| 5 | **Strong businesses** (on Predictions, "See all") | The four checks and the companies that pass | "Facts from official company reports. Strong businesses, not promised profits." |
| 6 | **Track record** | Calm or wild record, then up or down, year by year | The honesty moment (below). |

## The honesty moment: say it, don't hide it

- Read the numbers off the Track record page on the day; they update when the model is retested.
- Up or down: about **50%** over the last 5 years, no better than always guessing the common direction.
- Price range: held close to **9 times in 10**.
- Calm or wild: better than a coin flip, but only on the small share of forecasts where the model is confident. The page shows all three facts.

## Likely questions

- **"Why is up or down only 50%?"** "That is the honest score for direction, so we don't ask you to bet on it. Known news is already in the price. We put our effort into what can be predicted: how much it may move."
- **"Another app says 70% or 90%."** "Ask two things: was it tested on days the model never saw, and what does always guessing 'up' score on the same days?"
- **"How much should I buy?"** We don't say. That depends on your money and your risk. The range on $1,000 shows how much a normal day can move.
- **"Will the long-term companies make me money?"** We can't promise that. We tested whether such numbers pick winners 3 to 12 months ahead, and they couldn't do it reliably.
- **"Is it live data?"** It uses end-of-day prices. Predictions are made each night after the US close, before the next open.

## If something goes wrong

- **A page is blank or slow:** run `docker compose restart web api`, wait 20 seconds and reload.
- **No predictions shown:** they are made by the scheduler after each US close. Check `docker compose logs scheduler`.
