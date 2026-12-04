"""Yahoo Finance daily bars (free, no key) for markets the Twelve Data key doesn't cover.

shortcut: Yahoo's chart endpoint is unofficial and undocumented; it can change or rate-limit without notice.
Upgrade to a paid Twelve Data plan (or another licensed feed) for anything beyond personal research.
"""

import logging
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote as url_quote  # one path segment only, even if a caller skips the API's ticker check
from zoneinfo import ZoneInfo

import httpx

from app.providers.base import ProviderError, RawHistory

log = logging.getLogger(__name__)

BASE_URL = "https://query1.finance.yahoo.com/v8/finance/chart/"


class YahooProvider:
    name = "yahoo"

    def __init__(self, transport: httpx.BaseTransport | None = None):
        self._client = httpx.Client(base_url=BASE_URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=20.0,
                                    transport=transport)

    def daily_history(
        self, symbol: str, start: date | None, end: date | None, outputsize: int, market_params: dict | None = None
    ) -> RawHistory:
        # Yahoo writes share classes with '-' (BRK-B, BT-A.L) and marks the exchange with a suffix (.L, .NS)
        ticker = symbol.replace(".", "-") + (market_params or {}).get("yahoo_suffix", "")
        first = start or date.today() - timedelta(days=outputsize * 7 // 5 + 10)
        last = (end or date.today()) + timedelta(days=1)
        epoch = lambda d: int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())  # noqa: E731
        try:
            resp = self._client.get(url_quote(ticker, safe=""), params={"interval": "1d", "period1": epoch(first),
                                                    "period2": epoch(last), "events": "split"})
            data = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("yahoo request failed for %s: %s", ticker, type(exc).__name__)
            raise ProviderError("Market data provider is unreachable or returned invalid data") from exc

        if resp.status_code == 429:
            raise ProviderError("Yahoo Finance rate limit reached, retry in a minute", status_code=503)
        result = (data.get("chart") or {}).get("result")
        if resp.status_code == 404 or not result:
            log.warning("yahoo error %s for %s: %s", resp.status_code, ticker, (data.get("chart") or {}).get("error"))
            raise ProviderError(f"No daily data for symbol '{symbol}' on this market", status_code=404)

        res = result[0]
        meta = res.get("meta", {})
        tz = ZoneInfo(meta.get("exchangeTimezoneName") or "UTC")
        quote = (res.get("indicators", {}).get("quote") or [{}])[0]
        # London quotes most stocks in pence (GBp); store pounds so price x volume is real money
        currency = meta.get("currency")
        divisor = 100 if currency == "GBp" else 1
        currency = "GBP" if currency == "GBp" else currency
        rows = []
        for i, ts in enumerate(res.get("timestamp") or []):
            if quote.get("close", [None])[i] is None:  # Yahoo pads holidays/halts with nulls
                continue
            rows.append({"date": datetime.fromtimestamp(ts, tz).date().isoformat(), "volume": quote["volume"][i],
                         **{k: quote[k][i] / divisor for k in ("open", "high", "low", "close")
                            if quote[k][i] is not None}})
        return RawHistory(
            symbol=symbol,
            exchange=meta.get("fullExchangeName") or meta.get("exchangeName"),
            mic_code=None,
            currency=currency,
            exchange_timezone=meta.get("exchangeTimezoneName"),
            source=self.name,
            adjustment="splits",  # Yahoo's chart close is split-adjusted, not dividend-adjusted
            rows=rows[-outputsize:],
        )


class MarketRouter:
    """Twelve Data for the US when a key is set; Yahoo Finance for everything else."""

    name = "auto"

    def __init__(self, twelvedata, yahoo: YahooProvider):
        self.twelvedata, self.yahoo = twelvedata, yahoo

    def daily_history(self, symbol, start, end, outputsize, market_params=None) -> RawHistory:
        use_yahoo = self.twelvedata is None or "yahoo_suffix" in (market_params or {})
        return (self.yahoo if use_yahoo else self.twelvedata).daily_history(symbol, start, end, outputsize,
                                                                             market_params)


def market_provider(twelvedata_api_key: str) -> MarketRouter:
    from app.providers.twelvedata import TwelveDataProvider

    try:
        twelvedata = TwelveDataProvider(twelvedata_api_key)
    except ProviderError:  # no key: Yahoo serves the US too
        twelvedata = None
    return MarketRouter(twelvedata, YahooProvider())
