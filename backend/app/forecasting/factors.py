"""The common "what moves a share price" factors, and where each stands in MarketMind's model.

status: in_model = the model uses it now (its features are listed in dataset.GROUPS)
        no_history = we collect the data, but not enough past years of it to test fairly
        can_add = free data exists; not added yet
        removed = tested in the model, made forecasts worse, so taken out
        cannot = no honest, free, testable source
"""

from app.forecasting.dataset import FEATURES, GROUPS

FACTORS = [
    ("Supply and demand", "in_model", "More buyers than sellers pushes a price up. We see it in recent price moves, "
     "where the price sits against its own averages and its 52-week high and low."),
    ("Company earnings and revenue", "removed", "Tested in Dec 2026: profit and sales from SEC filings against the "
     "share price, the last earnings surprise and days since the report. Taking them out made both forecast types "
     "better over 2010-2026, so the model no longer uses them."),
    ("Future earnings guidance", "cannot", "What a company says about next year is spoken on earnings calls and "
     "isn't in a free, structured form we can test."),
    ("Profit margins and debt levels", "removed", "Tested: gross profit, profit and cash flow against assets, debt "
     "and profit not backed by cash, from SEC filings. Taking them out made both forecast types better, so the "
     "model no longer uses them."),
    ("Dividends and share buybacks", "in_model", "Buybacks show up as a falling share count in SEC filings. "
     "Dividend history isn't in the model yet."),
    ("New product launches or recalls", "cannot", "Only in news headlines, and we don't keep enough years of "
     "headlines to test whether they help."),
    ("Mergers and acquisitions", "can_add", "Companies file an 8-K with the SEC for deals. These are free, but each "
     "company's years of past filings must be downloaded first so the factor can be tested."),
    ("Leadership changes and layoffs", "can_add", "Also 8-K filings (executive changes, restructuring costs): free, "
     "after downloading their history."),
    ("Accounting errors or scandals", "can_add", "A restatement is an 8-K filing too. Rare, so it needs many years of "
     "history to test."),
    ("Analyst ratings and price targets", "cannot", "These come from paid data services."),
    ("Investor sentiment and market psychology", "in_model", "Measured from prices: momentum (RSI), short-term "
     "trend (MACD) and how unusual the last move was. Tested in Dec 2026 and left out because they lowered the "
     "hit rate of strong calls: Bollinger Bands, Stochastic and the VIX fear index."),
    ("Industry and sector trends", "removed", "Tested in Dec 2026: how the other companies in the stock's "
     "industry moved over the last day and week. It lowered the hit rate of strong calls, so it is not used."),
    ("Competitor performance", "can_add", "How rival companies in the same industry moved. Can be added from "
     "prices we already store."),
    ("Interest rates", "removed", "Tested in Dec 2026: the 10-year Treasury yield, its 20-day change and the "
     "yield curve. They made forecasts worse, so they are not used."),
    ("Inflation", "can_add", "Monthly, from the free FRED service (needs a free account). Changes slowly, so it "
     "rarely moves a one-day forecast."),
    ("Gross Domestic Product (GDP) growth", "can_add", "Quarterly, from FRED. Too slow to move a one-day forecast "
     "much."),
    ("Unemployment rates", "can_add", "Monthly, from FRED."),
    ("Consumer confidence and spending", "can_add", "Monthly, from FRED."),
    ("Currency exchange rates", "can_add", "The US dollar index is free from the same price source."),
    ("Supply chain conditions", "can_add", "Only roughly, through oil and shipping prices, which are free."),
    ("Government policies and regulations", "cannot", "Only in news; no testable free source."),
    ("Geopolitical events and political stability", "cannot", "Only in news; no testable free source."),
    ("Market liquidity and trading volume", "in_model", "How busy trading is compared with normal, and how much "
     "the price usually swings in a day."),
    ("Algorithmic and high-frequency trading", "cannot", "Happens within seconds and is invisible in daily data."),
    ("Market cycles (bull and bear markets)", "in_model", "How the S&P 500 did over the last day and week, and "
     "whether it is above its 50-day average (a rough sign of a rising market)."),
]


def factor_board(study: dict | None) -> dict:
    """Every factor with its status, the model inputs that stand for it, and its test result if it was tested."""
    rows = []
    for name, status, how in FACTORS:
        tested = {h: res.get(name) for h, res in (study or {}).get("horizons", {}).items() if name in res}
        rows.append({"name": name, "status": status, "how": how,
                     "inputs": [{"key": k, "label": FEATURES[k]} for k in GROUPS.get(name, [])], "tested": tested})
    return {"factors": rows, "study": study and {k: v for k, v in study.items() if k != "groups"}}
