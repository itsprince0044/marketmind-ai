"""SEC EDGAR adapter: official US company filings. Free, no API key, but the SEC requires a
User-Agent with a contact email and at most 10 requests/second.
https://www.sec.gov/os/accessing-edgar-data
"""

import html
import logging
import re
import threading
import time
import xml.etree.ElementTree as ET  # types only; parsing goes through defusedxml
from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx
from defusedxml.ElementTree import fromstring as safe_fromstring

from app.providers.base import ProviderError

log = logging.getLogger(__name__)

EASTERN = ZoneInfo("America/New_York")
MIN_INTERVAL = 0.12  # seconds between requests: stays under the SEC's 10/second limit
MAX_TEXT = 300_000  # characters of exhibit text we analyse


class SecEdgarProvider:
    name = "sec_edgar"

    def __init__(self, user_agent: str, transport: httpx.BaseTransport | None = None):
        if not user_agent or "@" not in user_agent:
            raise ProviderError("SEC_USER_AGENT is not configured (needs a name and contact email)", status_code=503)
        self._client = httpx.Client(headers={"User-Agent": user_agent}, timeout=20.0, transport=transport,
                                    follow_redirects=True)
        self._lock = threading.Lock()
        self._last = 0.0
        self._tickers: dict[str, tuple[str, str]] | None = None

    def _get(self, url: str) -> httpx.Response:
        with self._lock:  # global throttle, also across API threads
            wait = self._last + MIN_INTERVAL - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
        try:
            resp = self._client.get(url)
        except httpx.HTTPError as exc:
            raise ProviderError("SEC EDGAR is unreachable") from exc
        if resp.status_code == 404:
            raise ProviderError("Not found on SEC EDGAR", status_code=404)
        if resp.status_code in (403, 429):
            raise ProviderError("SEC EDGAR refused the request (check SEC_USER_AGENT, or slow down)", status_code=503)
        if resp.status_code >= 400:
            raise ProviderError(f"SEC EDGAR error {resp.status_code}")
        return resp

    def company_for(self, symbol: str) -> tuple[str, str]:
        """Ticker -> (10-digit CIK, company name)."""
        if self._tickers is None:
            data = self._get("https://www.sec.gov/files/company_tickers.json").json()
            self._tickers = {r["ticker"].upper(): (f"{int(r['cik_str']):010d}", r["title"]) for r in data.values()}
        # SEC writes class shares with "-" (BRK-B) where Twelve Data uses "." (BRK.B)
        found = self._tickers.get(symbol.upper().replace(".", "-"))
        if not found:
            raise ProviderError(f"{symbol} is not in the SEC's ticker list", status_code=404)
        return found

    def submissions(self, cik: str) -> dict:
        """Company profile plus its most recent filings (about the last year, or 1000 filings)."""
        return self._get(f"https://data.sec.gov/submissions/CIK{cik}.json").json()

    def exhibit_text(self, cik: str, accession: str, primary_doc: str) -> tuple[str, str]:
        """Plain text of an 8-K's press release (Exhibit 99.x) if present, else the 8-K itself. Returns (text, url)."""
        base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}"
        names = [i["name"] for i in self._get(f"{base}/index.json").json()["directory"]["item"]]
        exhibit = next((n for n in names if re.search(r"ex-?99", n, re.I) and n.lower().endswith((".htm", ".html", ".txt"))), None)
        url = f"{base}/{exhibit or primary_doc}"
        return html_to_text(self._get(url).text)[:MAX_TEXT], url

    def form4(self, cik: str, accession: str, primary_doc: str) -> dict:
        # the listed primary doc is an XSL-rendered view ("xslF345X05/x.xml"); the raw XML has the same name
        raw = primary_doc.rsplit("/", 1)[-1]
        base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}"
        return parse_form4(self._get(f"{base}/{raw}").text)


def parse_acceptance(value: str) -> datetime:
    # EDGAR's acceptanceDateTime ends in "Z" but the clock time is US Eastern (EDGAR runs on ET).
    # shortcut: based on EDGAR convention, not an official spec; verify against a known filing on first live run.
    naive = datetime.fromisoformat(value.rstrip("Z").split(".")[0])
    return naive.replace(tzinfo=EASTERN)


def html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    text = html.unescape(re.sub(r"(?s)<[^>]+>", " ", raw))
    return re.sub(r"\s+", " ", text).strip()


def _val(node: ET.Element | None, path: str) -> str | None:
    found = node.find(path) if node is not None else None
    return found.text.strip() if found is not None and found.text else None


def parse_form4(xml_text: str) -> dict:
    """Owner, role and non-derivative transactions from a Form 4 XML document."""
    root = safe_fromstring(xml_text.encode())
    owner = root.find("reportingOwner")
    rel = owner.find("reportingOwnerRelationship") if owner is not None else None
    roles = [r for r, tag in (("Director", "isDirector"), ("Officer", "isOfficer"), ("10% owner", "isTenPercentOwner"))
             if _val(rel, tag) in ("1", "true")]
    transactions = []
    for t in root.findall("nonDerivativeTable/nonDerivativeTransaction"):
        shares, price = _val(t, "transactionAmounts/transactionShares/value"), _val(t, "transactionAmounts/transactionPricePerShare/value")
        transactions.append({
            "date": _val(t, "transactionDate/value"),
            "code": _val(t, "transactionCoding/transactionCode"),
            "acquired_disposed": _val(t, "transactionAmounts/transactionAcquiredDisposedCode/value"),
            "shares": float(shares) if shares else None,
            "price": float(price) if price else None,
        })
    return {
        "owner": _val(owner, "reportingOwnerId/rptOwnerName"),
        "roles": roles,
        "officer_title": _val(rel, "officerTitle"),
        # checkbox added to Form 4 in 2023: trades under a pre-arranged Rule 10b5-1 plan
        "rule_10b5_1": _val(root, "aff10b5One") in ("1", "true"),
        "transactions": transactions,
    }


def parse_date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None
