import logging
from datetime import date

import httpx

from app.providers.base import ProviderError, RawHistory

log = logging.getLogger(__name__)

BASE_URL = "https://api.twelvedata.com"


class TwelveDataProvider:
    name = "twelvedata"

    def __init__(self, api_key: str, transport: httpx.BaseTransport | None = None):
        if not api_key:
            raise ProviderError("TWELVEDATA_API_KEY is not configured", status_code=503)
        # key goes in a header, not the URL, so it never shows up in logs or exception messages
        self._client = httpx.Client(
            base_url=BASE_URL,
            headers={"Authorization": f"apikey {api_key}"},
            timeout=20.0,
            transport=transport,
        )

    def daily_history(
        self, symbol: str, start: date | None, end: date | None, outputsize: int, market_params: dict | None = None
    ) -> RawHistory:
        params = {
            "symbol": symbol,
            "interval": "1day",
            **(market_params or {"country": "United States"}),  # selects the listing: country or mic_code
            "adjust": "splits",
            "order": "asc",
            "outputsize": outputsize,
        }
        if start:
            params["start_date"] = start.isoformat()
        if end:
            params["end_date"] = end.isoformat()

        try:
            resp = self._client.get("/time_series", params=params)
            data = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("twelvedata request failed for %s: %s", symbol, type(exc).__name__)
            raise ProviderError("Market data provider is unreachable or returned invalid data") from exc

        # Twelve Data often reports errors with HTTP 200 and status="error"
        if data.get("status") != "ok":
            code = data.get("code", resp.status_code)
            message = data.get("message", "unknown provider error")
            log.warning("twelvedata error %s for %s: %s", code, symbol, message)
            if code in (400, 404):
                raise ProviderError(f"No daily data for symbol '{symbol}' on this market", status_code=404)
            if code == 429:
                raise ProviderError("Provider rate limit reached, retry in a minute", status_code=503)
            if code in (401, 403):
                raise ProviderError("Provider rejected the API key or plan does not cover this data")
            raise ProviderError("Market data provider error")

        meta = data.get("meta", {})
        rows = [
            {
                "date": v.get("datetime"),
                "open": v.get("open"),
                "high": v.get("high"),
                "low": v.get("low"),
                "close": v.get("close"),
                "volume": v.get("volume"),
            }
            for v in data.get("values", [])
        ]
        return RawHistory(
            symbol=meta.get("symbol", symbol),
            exchange=meta.get("exchange"),
            mic_code=meta.get("mic_code"),
            currency=meta.get("currency"),
            exchange_timezone=meta.get("exchange_timezone"),
            source=self.name,
            adjustment="splits",
            rows=rows,
        )
