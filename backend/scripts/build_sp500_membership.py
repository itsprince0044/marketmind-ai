"""Rebuild point-in-time S&P 500 membership from Wikipedia's 'List of S&P 500 companies' page.

    python scripts/build_sp500_membership.py <current page.html> <older revision with changes table.html> <that revision's date> \
        > universe/sp500_membership.csv

Wikipedia dropped the "Selected changes" table from the page in Aug 2026, so the change log comes from
an older revision (API: action=parse&oldid=...). Differences between that revision's constituents and
today's are treated as changes on the revision date (exact dates unknown; at most a few months off).

Starts from today's constituents table and walks the change log backwards: a ticker
added on date d was not a member before d; a ticker removed on d was a member before d. Output rows:
ticker,name,start,end (end empty = still a member; start empty = member since before the change log).
Used by the ranking research to avoid survivorship bias (testing only on companies that are in the
index today). The change log is Wikipedia's, so it may have gaps; the report says so.
"""

import csv
import re
import sys
from datetime import datetime
from html.parser import HTMLParser


class Tables(HTMLParser):
    """Collects every <table id=...> as rows of cell text (rowspan-expanded)."""

    def __init__(self):
        super().__init__()
        self.tables: dict[str, list[list[str]]] = {}
        self._id = None
        self._depth = 0
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._spans: dict[int, tuple[int, str]] = {}  # column -> (rows left, text) from rowspan
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            if self._id is None and a.get("id"):
                self._id, self._depth = a["id"], 1
                self.tables[self._id] = []
            elif self._id is not None:
                self._depth += 1
        elif self._id is None:
            return
        elif tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
            self._rowspan = int(re.sub(r"\D", "", a.get("rowspan", "1")) or 1)
            self._colspan = int(re.sub(r"\D", "", a.get("colspan", "1")) or 1)
        elif tag in ("sup", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if self._id is None:
            return
        if tag in ("sup", "style"):
            self._skip = max(0, self._skip - 1)
        elif tag in ("td", "th") and self._cell is not None:
            self._fill_spans()
            text = " ".join("".join(self._cell).split())
            for _ in range(self._colspan):
                if self._rowspan > 1:
                    self._spans[len(self._row)] = (self._rowspan - 1, text)
                self._row.append(text)
                self._fill_spans()
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self._fill_spans()
            self.tables[self._id].append(self._row)
            self._row = None
        elif tag == "table":
            self._depth -= 1
            if self._depth == 0:
                self._id = None
                self._spans = {}

    def _fill_spans(self):
        while len(self._row) in self._spans:
            left, text = self._spans.pop(len(self._row))
            self._row.append(text)
            if left > 1:
                self._spans[len(self._row) - 1] = (left - 1, text)

    def handle_data(self, data):
        if self._cell is not None and not self._skip:
            self._cell.append(data)


def parse_date(s: str):
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(s.strip(), fmt).date()
        except ValueError:
            pass
    return None


def constituents(path: str) -> tuple[dict[str, str], Tables]:
    p = Tables()
    p.feed(open(path, encoding="utf-8").read())
    return {r[0].replace(".", "-"): r[1] for r in p.tables["constituents"][1:] if len(r) > 1}, p


def main(current_path: str, old_path: str, old_date: str) -> int:
    current, _ = constituents(current_path)
    old, p = constituents(old_path)
    as_of = datetime.strptime(old_date, "%Y-%m-%d").date()
    changes = [(as_of, t, current[t], "", "") for t in current.keys() - old.keys()]
    changes += [(as_of, "", "", t, old[t]) for t in old.keys() - current.keys()]
    for r in p.tables["changes"]:
        d = parse_date(r[0]) if r else None
        if d is None or len(r) < 5:
            continue  # header rows
        changes.append((d, r[1].replace(".", "-"), r[2], r[3].replace(".", "-"), r[4]))
    changes.sort(reverse=True)  # newest first: walk back in time

    # open intervals keyed by ticker: start is unknown until we meet the "added" change
    spans: list[dict] = []
    open_ = {t: {"ticker": t, "name": n, "start": None, "end": None} for t, n in current.items()}
    for d, add_t, add_n, rem_t, rem_n in changes:
        if add_t and add_t in open_:
            open_[add_t]["start"] = d
            spans.append(open_.pop(add_t))
        if rem_t:
            if rem_t in open_:  # same ticker re-added later: close that later span first
                spans.append(open_.pop(rem_t))
            open_[rem_t] = {"ticker": rem_t, "name": rem_n, "start": None, "end": d}
    spans.extend(open_.values())

    w = csv.writer(sys.stdout)
    w.writerow(["ticker", "name", "start", "end"])
    for s in sorted(spans, key=lambda s: (s["ticker"], s["start"] or datetime.min.date())):
        w.writerow([s["ticker"], s["name"], s["start"] or "", s["end"] or ""])
    oldest = min(c[0] for c in changes)
    print(f"current={len(current)} changes={len(changes)} oldest_change={oldest} spans={len(spans)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
