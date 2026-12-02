"""Supported markets. Adding one = a row here (if exchange_calendars has its calendar and the provider covers it)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Market:
    code: str
    name: str
    calendar: str  # exchange_calendars code: holidays, half-days, session times
    provider_params: dict  # how Twelve Data selects this market's listings
    index_proxy: str  # liquid index ETF used for the market dashboard, regime labels and forecast features
    index_name: str
    data_plan: str  # Twelve Data plan needed, so the UI can say why data is missing
    note: str = ""


MARKETS: dict[str, Market] = {
    "US": Market("US", "United States (NYSE / Nasdaq)", "XNYS", {"country": "United States"},
                 "SPY", "SPDR S&P 500 ETF", "Basic (free)"),
    "UK": Market("UK", "United Kingdom (London Stock Exchange)", "XLON", {"mic_code": "XLON"},
                 "ISF", "iShares Core FTSE 100 ETF", "Grow or higher",
                 "Most LSE prices are quoted in pence (GBp), not pounds; the currency shown is the provider's."),
    "IN": Market("IN", "India (NSE)", "XBOM", {"mic_code": "XNSE"},
                 "NIFTYBEES", "Nippon India Nifty 50 BeES ETF", "Grow or higher",
                 "Trading days use the BSE calendar (exchange_calendars has no NSE calendar; the two exchanges "
                 "publish the same trading holidays). The calendar only extends as far as BSE has published holidays."),
    "PH": Market("PH", "Philippines (PSE)", "XPHS", {"mic_code": "XPHS"},
                 "FMETF", "First Metro Philippine Equity ETF", "Ultra or higher"),
}

# Requested but not buildable yet: no exchange calendar in exchange_calendars and not covered by Twelve Data.
UNSUPPORTED = {
    "VN": "Vietnam (HOSE/HNX): no exchange calendar available and not covered by Twelve Data.",
    "NP": "Nepal (NEPSE): no exchange calendar available and not covered by Twelve Data.",
}
