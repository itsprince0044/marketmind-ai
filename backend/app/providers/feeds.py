"""Free public feeds: news headlines (Yahoo Finance and Google News RSS), the Nasdaq earnings and
dividend calendars (US listings), and past dividends from Yahoo's chart API (all markets).

shortcut: all of these are unofficial, undocumented endpoints that can change or rate-limit without notice.
Swap in a licensed news / corporate-actions feed before serving anyone beyond personal research.
"""

import logging
import re
# ElementTree never fetches external entities (no XXE), and expat >= 2.4.1 blocks billion-laughs expansion
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import quote, urlparse
from zoneinfo import ZoneInfo

import httpx

from app.providers.base import ProviderError

log = logging.getLogger(__name__)

YAHOO_RSS = "https://feeds.finance.yahoo.com/rss/2.0/headline"
GOOGLE_NEWS = "https://news.google.com/rss/search"
NASDAQ = "https://api.nasdaq.com/api/calendar/"
YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/"


def safe_url(url: str | None) -> str | None:
    """Only http(s) links reach the page: a javascript: link in a feed would run in the reader's browser."""
    return url if url and urlparse(url).scheme in ("http", "https") else None


class Feeds:
    def __init__(self, transport: httpx.BaseTransport | None = None):
        self._client = httpx.Client(headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json, */*"},
                                    timeout=20.0, follow_redirects=True, transport=transport)

    def _get(self, url: str, **params) -> httpx.Response:
        try:
            resp = self._client.get(url, params=params)
        except httpx.HTTPError as exc:
            raise ProviderError(f"Feed unreachable: {urlparse(url).netloc}") from exc
        if resp.status_code != 200:
            raise ProviderError(f"Feed {urlparse(url).netloc} returned HTTP {resp.status_code}",
                                status_code=503 if resp.status_code == 429 else 502)
        return resp

    # ---------- headlines ----------

    def headlines(self, *, yahoo_ticker: str | None = None, google_query: str | None = None,
                  google_region: str = "US") -> tuple[str, list[dict]]:
        """(source, items) from Yahoo's per-ticker RSS or a Google News search."""
        if yahoo_ticker:
            resp = self._get(YAHOO_RSS, s=yahoo_ticker, region="US", lang="en-US")
            return "yahoo_rss", parse_rss(resp.text)
        resp = self._get(GOOGLE_NEWS, q=google_query, hl=f"en-{google_region}", gl=google_region,
                         ceid=f"{google_region}:en")
        return "google_news", parse_rss(resp.text)

    def og_image(self, url: str) -> str:
        """The picture a publisher attached to an article (its og:image), or "" if none. Reads at most 300 kB."""
        try:
            with self._client.stream("GET", url, headers={"Accept": "text/html"}) as resp:
                if resp.status_code != 200:
                    raise ProviderError(f"Article {urlparse(url).netloc} returned HTTP {resp.status_code}")
                html = b""
                for chunk in resp.iter_bytes():
                    html += chunk
                    if len(html) > 300_000 or b"</head>" in html:
                        break
        except httpx.HTTPError as exc:
            raise ProviderError(f"Article unreachable: {urlparse(url).netloc}") from exc
        return parse_og_image(html.decode("utf-8", "replace"))

    # ---------- calendars ----------

    def nasdaq_calendar(self, kind: str, day: date) -> list[dict]:
        """kind 'earnings' or 'dividends': every US listing reporting / going ex-dividend on `day`."""
        try:
            data = self._get(NASDAQ + kind, date=day.isoformat()).json().get("data") or {}
        except ValueError as exc:
            raise ProviderError("Nasdaq calendar returned invalid data") from exc
        rows = (data.get("calendar") or data).get("rows") if kind == "dividends" else data.get("rows")
        return rows or []

    def yahoo_profile(self, ticker: str) -> dict:
        """{name, currency, dividends: [{date, amount}]} with the last two years of ex-dividend dates.
        Pence are converted to pounds."""
        try:
            res = (self._get(YAHOO_CHART + quote(ticker, safe=""), interval="1d", range="2y", events="div")
                   .json().get("chart") or {}).get("result")
        except ValueError as exc:
            raise ProviderError("Yahoo chart returned invalid data") from exc
        if not res:
            raise ProviderError(f"No Yahoo data for {ticker}", status_code=404)
        meta, events = res[0].get("meta", {}), (res[0].get("events") or {}).get("dividends") or {}
        tz = ZoneInfo(meta.get("exchangeTimezoneName") or "UTC")
        currency = meta.get("currency")
        divisor = 100 if currency == "GBp" else 1
        return {"name": meta.get("longName") or meta.get("shortName"),
                "currency": "GBP" if currency == "GBp" else currency,
                "dividends": [{"date": datetime.fromtimestamp(e["date"], tz).date(), "amount": e["amount"] / divisor}
                              for e in events.values() if e.get("amount") is not None]}


def parse_og_image(html: str) -> str:
    """content of <meta property="og:image">, whatever the attribute order; "" if missing or not http(s)."""
    for tag in re.findall(r"<meta\b[^>]*>", html, re.I):
        if re.search(r"""property\s*=\s*["']og:image["']""", tag, re.I):
            m = re.search(r"""content\s*=\s*["']([^"']+)["']""", tag, re.I)
            return (safe_url(unescape(m.group(1)).strip()) or "")[:1000] if m else ""
    return ""


def parse_rss(text: str) -> list[dict]:
    """RSS 2.0 items -> [{title, publisher, url, published_at}]. Items without a safe link or a date are skipped."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ProviderError("News feed returned invalid XML") from exc
    items = []
    for it in root.iter("item"):
        title, url = (it.findtext("title") or "").strip(), safe_url((it.findtext("link") or "").strip())
        try:
            published = parsedate_to_datetime(it.findtext("pubDate") or "").astimezone(timezone.utc)
        except (TypeError, ValueError):
            continue
        if not title or not url:
            continue
        publisher = (it.findtext("source") or "").strip() or None
        if publisher and title.endswith(f" - {publisher}"):  # Google appends the publisher to the title
            title = title[: -len(publisher) - 3]
        items.append({"title": title[:500], "publisher": publisher or urlparse(url).netloc.removeprefix("www."),
                      "url": url[:1000], "published_at": published})
    return items
