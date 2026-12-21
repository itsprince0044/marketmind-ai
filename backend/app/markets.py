"""Supported markets. Adding one = a row here (if exchange_calendars has its calendar and the provider covers it)."""

from dataclasses import dataclass

from app.config import get_settings


@dataclass(frozen=True)
class Market:
    code: str
    name: str
    calendar: str  # exchange_calendars code: holidays, half-days, session times
    provider_params: dict  # how the provider selects this market's listings (Twelve Data country, or Yahoo suffix)
    index_proxy: str  # liquid index ETF used for the market dashboard, regime labels and forecast features
    index_name: str
    data_source: str  # shown in the UI next to every price
    note: str = ""


MARKETS: dict[str, Market] = {
    "US": Market("US", "United States (NYSE / Nasdaq)", "XNYS", {"country": "United States"},
                 "SPY", "SPDR S&P 500 ETF",
                 # name the provider actually in use (market_provider picks Twelve Data only when a key is configured)
                 "Twelve Data" if get_settings().twelvedata_api_key else "Yahoo Finance (free, unofficial)"),
    "UK": Market("UK", "United Kingdom (London Stock Exchange)", "XLON", {"yahoo_suffix": ".L"},
                 "ISF", "iShares Core FTSE 100 ETF", "Yahoo Finance (free, unofficial)",
                 "Prices are in pounds (GBP); the LSE's pence quotes are converted on ingestion."),
    "IN": Market("IN", "India (NSE)", "XBOM", {"yahoo_suffix": ".NS"},
                 "NIFTYBEES", "Nippon India Nifty 50 BeES ETF", "Yahoo Finance (free, unofficial)",
                 "Trading days use the BSE calendar (exchange_calendars has no NSE calendar; the two exchanges "
                 "publish the same trading holidays). The calendar only extends as far as BSE has published holidays."),
}

# US market-wide series from Yahoo (free), stored like a stock but never forecast: model inputs only.
MACRO = ("^VIX",)  # the fear index: market-mood card and careful mode

# Requested but not buildable yet: no free data source (or no exchange calendar).
UNSUPPORTED = {
    "PH": "Philippines (PSE): Yahoo Finance has no PSE data; needs a Twelve Data Ultra plan (calendar XPHS is ready).",
    "VN": "Vietnam (HOSE/HNX): no exchange calendar available and not covered by Twelve Data.",
    "NP": "Nepal (NEPSE): no exchange calendar available and not covered by Twelve Data.",
}
