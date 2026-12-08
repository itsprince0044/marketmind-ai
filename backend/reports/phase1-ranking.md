# Phase 1: can we rank S&P 500 stocks by their chance to beat the market next week?

Run 2026-12-04 · `python -m app.studies.rank run` · raw numbers in `research_cache/rank_results.json`

## The test

- **Question:** every week, score every stock in the S&P 500 *on that date*, "buy" the top 10 for 5
  trading days, and compare with SPY (the S&P 500 ETF).
- **Data:** 2008–2026 daily prices for 593 companies: today's members plus 116 former members
  (point-in-time membership rebuilt from Wikipedia's change log).
- **Test period:** 748 weeks (Jan 2012 – Nov 2026), walk-forward. Each year's model is trained only on
  data that ends two weeks before that year starts.
- **Model:** LightGBM on 18 features (momentum, reversal, trend, RSI, MACD, volume, volatility, 52-week
  range), ranked against the same day's peers, plus 3 market features.
- **Costs:** 0.10% per buy or sell, charged on the part of the portfolio that changes each week.
- **Baselines:** 12-1 month momentum, 1-week reversal, random picks.
- **Pass rules (fixed before the run):** after costs the top 10 must beat SPY on average, with
  t-stat ≥ 2, in at least 60% of years, with ≥ 52% of picks beating SPY, and do better than the best
  baseline.

## Result: did not pass

| Point-in-time (honest) | Model | Momentum | Reversal | Random |
|---|---:|---:|---:|---:|
| Top 10 vs SPY, per week, before costs | +0.20% | +0.16% | +0.24% | +0.11% |
| Top 10 vs SPY, per week, **after costs** | **+0.02%** | +0.12% | +0.05% | −0.09% |
| … per year, after costs | +1.1% | +6.5% | +2.4% | −4.7% |
| t-stat (≥ 2 means unlikely to be luck) | 0.22 | 1.09 | 0.38 | −1.72 |
| Picks that beat SPY | 51.0% | 51.0% | 49.9% | 50.4% |
| Years with a positive result | 40% | 73% | 47% | 33% |
| Bottom 10 vs SPY, per week | **−0.17%** | +0.09% | −0.03% | −0.02% |
| Top 10% minus bottom 10%, per week | **+0.34% (t 3.25)** | +0.06% | +0.23% | +0.03% |
| Share of the top 10 replaced each week | 92% | 17% | 95% | 98% |

Pass rules: average above zero ✅ · t-stat ✗ (0.22) · 60% of years ✗ (40%) · 52% hit rate ✗ (51.0%) ·
beats momentum ✗.

## What it means

1. **There is a real signal, but it's small.** The model separates stronger from weaker stocks:
   the top 10% beat the bottom 10% by 0.34% a week, with a t-stat of 3.25, and its ranking
   correlates with outcomes (t 3.0). This isn't noise.
2. **It doesn't survive being turned into "buy these 10".** Ten names are too few to average out
   noise. The model replaces 92% of its picks every week, and the trading costs eat almost all of the
   0.20% gross edge.
3. **Its probabilities are overconfident.** When it says "60%+ chance to beat SPY", the real rate was
   51%. Showing those numbers to users as they are would mislead them.
4. **Survivorship bias is huge, and it's how most "AI stock picker" demos fool people.** The same
   study on today's members only (as if they'd always been in the index) shows the model at +14.5% a
   year (t 2.6) and momentum at **+32.6% a year (t 4.5)**. Almost all of that disappears with honest
   membership. Without this fix we would have shipped a section that looked brilliant and wasn't.
5. **Avoid-lists look more promising than buy-lists.** The model's bottom 10 lagged SPY by 0.17% a
   week, while its top 10 barely beat it.
6. **A confidence filter hints at something.** In the 10% of weeks where the model was most
   confident, 54% of picks beat SPY (+0.78% a week). That's only 75 weeks (t 1.35), so it's not
   proven.

## Caveats

- 177 former members have no Yahoo data (mostly takeovers and bankruptcies). Takeovers tend to jump and
  failures tend to crash, so the direction of the remaining bias is unclear.
- Membership dates come from Wikipedia's change log. Changes after 2026-08-10 are dated to that day.
- The 0.10%-per-side cost is an estimate. With zero costs the model's top 10 earns about +10% a year,
  but real users can't trade for free.
- One model setting, not tuned. Tuning on these same years and then reporting the best result would
  overstate it.

## Recommended next steps (Phase 1b, still research only)

1. **Trade less:** hold for a month, or keep a stock until it falls out of the top 30, to cut the 92%
   weekly turnover.
2. **Use bigger groups:** test the top 10% (≈ 50 stocks) rather than the top 10, since that's where
   the signal is statistically solid.
3. **Test an "avoid list"** (weakest outlook) on its own, with its own pass rules.
4. **Calibrate the probabilities** (isotonic regression) so that "60%" really means 60%.
5. **Add new information** that prices alone don't have: earnings surprises and estimate revisions
   (needs a historical earnings data source), and news sentiment.

The dashboard stays as it is until a version passes rules fixed before its run.

---

# Phase 1b: trade less, bigger groups, a monthly horizon, avoid-lists, calibration

Run 2026-12-04 · `python -m app.studies.rank_1b` · raw numbers in `research_cache/rank_1b_results.json`

- **Setup:** the same honest test as Phase 1. Every variant is compared with momentum, reversal and
  random picks built the same way.
- **Stricter pass bar:** t ≥ 2.5 (or t ≤ −2.5 for avoid lists), because six variants were tested at
  once.
- **No trading costs for avoid lists:** they are warnings, not trades.

| Variant | Model vs SPY after costs, per year | t | Picks right | Best simple rule (same setup) | Passed |
|---|---:|---:|---:|---|:--:|
| W-hold30: weekly, 10 stocks, hold while in the top 30 | +3.0% | 0.64 | 51.4% | momentum +6.4% (t 1.15) | ✗ |
| W-decile: weekly, top 10% (~43 stocks) | +1.1% | 0.31 | 51.0% | momentum +2.1% | ✗ |
| M-top10: monthly model, 10 stocks | −1.6% | −0.50 | 49.6% | momentum +6.3% (t 1.26) | ✗ |
| M-decile: monthly model, top 10% | −2.9% | −1.27 | 48.3% | momentum +1.3% | ✗ |
| **W-avoid10: weekly model, bottom 10** | **−8.4%** | **−1.92** | **52.9% lagged SPY** | reversal −1.7% | ✗ (4 of 5 checks) |
| M-avoid10: monthly model, bottom 10 | −2.8% | −0.78 | 51.4% lagged | reversal −2.8% | ✗ |

**Calibration works, and it tells the truth.** Isotonic calibration (walk-forward) cut the gap between
stated and real probability from 2.3 to 0.7 points (weekly) and from 5.2 to 1.6 points (monthly).
After calibration, about 99% of stock-weeks land between 48% and 52%. The extreme values that are
left cover a few hundred rows and aren't reliable.

## What Phase 1 + 1b show

1. **Price and volume data alone don't give a buy list we could honestly sell.** None of 7 buy-side
   setups passed. The model's small signal disappears once trading costs are charged, and a
   one-line momentum rule matched or beat it in every buy-side setup (though momentum didn't pass
   either). This matches what academic research has found for large US stocks.
2. **The monthly model has no signal:** about 0% before costs. Everything Phase 1 found is short-term.
3. **The "weakest outlook" list is the one real lead.** It lagged SPY by 8.4% a year, beat every
   baseline, held up in 73% of years and passed 4 of the 5 rules. Its t-stat (−1.92) falls short of
   the −2.5 bar. It is a candidate, not proof.
4. **Honest probabilities are boring.** Calibrated, almost every stock is 48–52%. Showing users
   "73% chance to rise" would be false.

## Next options

- **A. New information (Phase 2 research):**
  - Company fundamentals from SEC filings, which we already connect to, dated by when they were
    filed: value, profitability, asset growth, accruals.
  - Earnings surprises.
  - These are the best-documented sources of excess returns, and price data doesn't contain them.
- **B. Silent live test of the avoid list:** each week, log its 10 names without showing them to
  users, then score them against SPY after the fact. After 6–12 months that's a true out-of-sample
  check that no backtest can give.
- **Until then:** no buy/sell sections on the dashboard. The existing watch-style signals (scanner,
  upcoming earnings) make no prediction claims, so they can stay.

---

# Phase 2: adding company fundamentals from SEC filings

Run 2026-12-04 · `python -m app.studies.rank_fund fetch|run` · raw numbers in `research_cache/rank_fund_results.json`

**Data:**
- SEC XBRL "companyfacts" for 591 of 617 current and former members: 16 skipped because the ticker
  now belongs to another company, 10 with no SEC data. 85% of stock-days have fundamentals.
- Each number is used from the day after the SEC first received it, at its original (unrestated)
  value.
- Market value uses split-consistent share counts.

**Features added:**
- Value: earnings, book, sales and cash flow relative to market value.
- Quality: gross profit and net income relative to assets, and accruals.
- Growth: assets and revenue.
- Earnings surprise (SUE) and days since the last report.

**Test:** the same honest setup and the same pass rules as Phase 1b. The model also had to beat the
price-only model.

| Variant | Price + fundamentals model, per year | t | Price-only model | Best alternative | Passed |
|---|---:|---:|---:|---|:--:|
| W-hold30 (buy, weekly) | +0.9% | 0.20 | +3.0% | momentum +6.4% (t 1.15) | ✗ |
| **W-avoid10 (avoid, weekly)** | **−8.8%** | **−2.05** | −8.4% (t −1.92) | — | ✗ (4 of 5) |
| M-top10 (buy, monthly) | −1.7% | −0.57 | −1.6% | momentum +6.3% (t 1.26) | ✗ |
| M-decile (buy, monthly) | −2.6% | −1.28 | −2.9% | momentum +1.3% | ✗ |
| M-avoid10 (avoid, monthly) | −4.6% | −1.32 | −2.8% | — | ✗ (4 of 5) |

## What it shows

1. **Fundamentals added nothing measurable** for S&P 500 stocks over weeks or months. Buy-side results
   didn't improve. The avoid lists got slightly stronger (weekly t −1.92 → −2.05; monthly −0.78 →
   −1.32), but neither reached −2.5.
2. **The classic one-idea strategies were flat here:**
   - Value: +0.8% to +3% a year, t ≤ 0.6.
   - Quality: −2.9% to +0.1%.
   - Earnings surprise: +2% to +3.4%, t ≤ 1.35.

   This matches research on large US stocks since about 2010: these effects have been weak or absent
   in the most-watched companies.
3. **The one consistent lead across all three phases is the weekly avoid list.** Its stocks lagged
   SPY by 8–9% a year in every version, beat all alternatives and held up in 67–73% of years. But it
   has never cleared the strict bar, and the more versions we test, the more likely one clears it by
   luck. Testing it on new data that the model has never seen is the only honest way to settle it.

## Recommendation

- **Don't build buy/sell sections from this data.** Three phases and 18 honest variants found no buy
  signal that survives costs.
- **Start the silent forward test of the weekly avoid list** (price + fundamentals model):
  - Every Friday after the close, store its 10 names. Users never see them.
  - Score them against SPY the next Friday.
  - Pass rule, fixed now: after 52 weeks, lagging SPY on average with t ≤ −2.0 (one variant, so the
    bar for multiple tests no longer applies). Only then consider a "weakest outlook" section.
- **Product direction meanwhile:** compete on what the data does support. Honest, sourced context,
  calibrated odds, and catalyst watch lists (earnings dates, unusual volume, 52-week extremes) make no
  claims we can't back.
- **If stock-picking research continues:** less-watched markets (mid and small caps) and longer
  horizons (3–12 months) are where these effects have historically been stronger. Both need new data
  and the same honest testing.

---

# Phase 3: longer horizons (3, 6, 12 months) and mid-size companies (S&P 400)

**Question:** Phase 2 suggested that stock-picking effects are stronger over months and in less-watched
companies. Do any lists pass when held 3–12 months, in the S&P 500 or the S&P MidCap 400?

**Setup (fixed before the first run, `app/studies/rank_long.py`):**
- Point-in-time membership for both indexes. The S&P 400 list was rebuilt from Wikipedia's change log
  (630 changes since Jan 2012; the implied index size is 432 in 2013 and 400 today, so it is close to
  complete).
- A new group every month, held 63, 126 or 252 sessions. Groups overlap, so t-stats use Newey-West errors.
- Benchmark: the equal-weighted average member of the same index that day, so a list scores only by
  picking better companies, not by being smaller or larger than SPY.
- Lists: top 10% and bottom 10% of 8 scores (the price + fundamentals model, momentum, value, quality,
  earnings surprise, low volatility, trend, random). Costs: 0.10% per side (large), 0.25% (mid).
- Pass rule: right direction, t ≥ 3.0 (96 lists tested) and right in at least 60% of years; the model
  must also beat every single-idea score.

**Data coverage:** S&P 400 prices were found for 731 of 978 tickers. 189 have no Yahoo history (mostly
companies acquired or delisted) and 51 tickers now belong to a different company. On average 300 of the
~400 members are scored each month. The missing ones are mostly companies that disappeared, so mid-cap
results lean towards survivors; treat them as optimistic.

**Results, top 10% per year vs the average member (t):**

| Score | Large 3m | Large 6m | Large 12m | Mid 3m | Mid 6m | Mid 12m |
|---|---:|---:|---:|---:|---:|---:|
| Price + fundamentals model | −0.7 (−0.6) | +0.8 (0.7) | +0.3 (0.2) | +0.3 (0.2) | +0.8 (0.7) | +0.8 (0.4) |
| Momentum | +2.2 (1.1) | +2.8 (1.5) | +2.4 (1.6) | +1.5 (0.6) | +1.7 (0.8) | +1.4 (0.8) |
| Value | −0.9 (−0.4) | −0.6 (−0.3) | +0.3 (0.2) | +2.1 (1.5) | +2.1 (1.6) | +2.9 (1.8) |
| Trend | +1.3 (0.8) | +2.5 (1.6) | +2.7 (2.0) | −1.0 (−0.6) | +0.7 (0.4) | +1.5 (1.0) |
| Low volatility | −3.6 (−1.8) | −3.4 (−2.0) | −4.0 (−2.2) | −5.4 (−2.9) | −4.2 (−2.3) | −4.2 (−2.0) |
| Random | −0.9 (−1.9) | −0.1 (−0.4) | +0.3 (1.3) | −3.1 (−3.8) | −1.8 (−3.2) | −0.5 (−1.0) |

**Passed: none of the 96 lists.**

## What it shows

1. **Longer holding didn't create a signal.** The model is near zero at every horizon. Momentum and trend
   lean positive in large companies (+2–3% a year) but never reach t 2.
2. **Mid-size companies didn't either.** Value is the most consistent there (+2–3% a year, t up to 1.8),
   in line with published research, but far from the bar. The model's mid-cap avoid list lagged by 2–3%
   a year (t about −2), but random lists lagged by a similar amount: mid-cap returns are skewed by a few
   huge winners that a 10% sample usually misses, so "beating the average member" is harder than it
   looks.
3. **Calm stocks lagged everywhere** (−3.4% to −5.4% a year). 2012–2026 rewarded risky, volatile stocks;
   that describes the period, not a rule to rely on.
4. **Together with Phases 1–2:** 114 honest variants and no buy or avoid list that passes. Picking
   winners in US large and mid caps from public price and filing data is not something this app can
   honestly offer. The forward test of the weekly avoid list continues; it is the only open lead.
