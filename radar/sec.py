"""SEC EDGAR: full-text search over fresh filings, document snippets, shares outstanding, insider buys."""
from __future__ import annotations

import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import date, timedelta

import cache
from radar import net

SUFFIXES = {"inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited", "plc", "se", "nv", "sa",
            "ag", "llc", "lp", "the", "holdings", "holding", "group", "ab", "as", "asa", "oyj", "spa", "bv", "kgaa", "de",
            "adr", "ads", "class", "a", "b", "pharma", "pharmaceuticals", "pharmaceutical", "therapeutics", "biosciences",
            "bio", "biotherapeutics", "biopharma", "biopharmaceuticals", "biotech", "biotechnology", "medical", "sciences"}


def norm_name(name: str, keep_sector_words: bool = False) -> str:
    s = re.sub(r"\s*/\s*[a-z]{2,3}\s*$", "", name.lower())          # "VERTEX PHARMACEUTICALS INC / MA"
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s.replace("&", " and "))
    words = s.split()
    while words and words[-1] in SUFFIXES and (len(words) > 1):
        if keep_sector_words and words[-1] not in {"inc", "incorporated", "corp", "corporation", "co", "company", "ltd",
                                                   "limited", "plc", "se", "nv", "sa", "ag", "llc", "lp", "ab", "as",
                                                   "asa", "oyj", "spa", "bv", "kgaa", "de", "adr", "ads", "class", "a", "b"}:
            break
        words.pop()
    return " ".join(w for w in words if w != "the")


def ticker_map() -> dict[str, dict]:
    """ticker -> {cik, name}; plus a name index for matching sponsors / news to listed companies."""
    raw = cache.get("radar:tickers", 24, lambda: json.loads(net.sec_get("https://www.sec.gov/files/company_tickers.json")))
    out = {}
    for v in raw.values():
        out.setdefault(v["ticker"].upper(), {"cik": int(v["cik_str"]), "name": v["title"], "ticker": v["ticker"].upper()})
    return out


def name_index(tmap: dict[str, dict]) -> dict[str, dict]:
    """normalized company name -> first (primary) listing."""
    idx: dict[str, dict] = {}
    for t, v in tmap.items():
        for key in {norm_name(v["name"]), norm_name(v["name"], keep_sector_words=True)}:
            if len(key) >= 3:
                idx.setdefault(key, v)
    return idx


def search(query: str, forms: str, days: int, page_limit: int = 2) -> list[dict]:
    """EDGAR full-text search (same backend as efts.sec.gov / sec.gov/edgar/search)."""
    end = date.today()
    start = end - timedelta(days=days)
    hits = []
    for page in range(page_limit):
        params = {"q": query, "forms": forms, "dateRange": "custom", "startdt": start.isoformat(),
                  "enddt": end.isoformat(), "from": page * 100}
        url = "https://efts.sec.gov/LATEST/search-index?" + urllib.parse.urlencode(params)
        data = cache.get(f"radar:efts:{url}", 5, lambda: json.loads(net.sec_get(url)))
        batch = data.get("hits", {}).get("hits", [])
        for h in batch:
            src = h.get("_source", {})
            adsh, _, fname = h.get("_id", "").partition(":")
            m = re.match(r"^(.*?)\s+\(([^)]*)\)\s+\(CIK (\d+)\)", (src.get("display_names") or [""])[0])
            if not m or not fname:
                continue  # no ticker = not listed (private placements, funds ...)
            cik = int(m[3])
            hits.append({"name": m[1].strip(), "ticker": m[2].split(",")[0].strip().upper(), "cik": cik,
                         "form": src.get("form"), "file_type": src.get("file_type"), "filed": src.get("file_date"),
                         "adsh": adsh, "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{adsh.replace('-', '')}/{fname}"})
        if len(batch) < 100:
            break
    return hits


FETCHED = [0]  # documents actually downloaded this run (cache hits are free)
SENT_SPLIT = re.compile(r"(?<=[.;!?])\s+(?=[A-Z(\"])|\s+[•●▪]\s+")


def snippets(url: str, pattern: str, max_chars: int = 600_000) -> list[str]:
    """Sentences of a filing that match pattern (cached for weeks; filings never change)."""
    def fetch():
        FETCHED[0] += 1
        text = net.html_text(net.sec_get(url))[:max_chars]
        rx = re.compile(pattern, re.I)
        found = []
        for s in SENT_SPLIT.split(text):
            if rx.search(s) and 25 < len(s) < 1200:
                found.append(s.strip())
            if len(found) >= 12:
                break
        return found
    return cache.get(f"radar:snip:{url}:{pattern}", 24 * 30, fetch)


def shares_outstanding(cik: int) -> float | None:
    def fetch():
        url = f"https://data.sec.gov/api/xbrl/companyconcept/CIK{cik:010d}/dei/EntityCommonStockSharesOutstanding.json"
        facts = json.loads(net.sec_get(url)).get("units", {}).get("shares", [])
        if not facts:
            return None
        newest = max(facts, key=lambda f: (f.get("filed", ""), f["end"]))
        # companies with several share classes report one fact per class in the same filing: add them up
        return sum(f["val"] for f in facts if f.get("accn") == newest.get("accn") and f["end"] == newest["end"])
    try:
        return cache.get(f"radar:shares:{cik}", 24 * 7, fetch)
    except Exception:
        return None


def insider_buys(cik: int, days: int = 90) -> dict:
    """Open-market purchases (Form 4, code P) by officers/directors in the last `days`."""
    try:
        sub = cache.get(f"radar:sub:{cik}", 12,
                        lambda: json.loads(net.sec_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")))
    except Exception:
        return {"buyers": [], "value": 0.0}
    r = sub.get("filings", {}).get("recent", {})
    since = (date.today() - timedelta(days=days)).isoformat()
    buyers, total, n = set(), 0.0, 0
    for i, form in enumerate(r.get("form", [])):
        if r["filingDate"][i] < since:
            break
        if form != "4" or n >= 10:
            continue
        n += 1
        accn, doc = r["accessionNumber"][i], r["primaryDocument"][i].split("/")[-1]
        url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accn.replace('-', '')}/{doc}"

        def fetch():
            root = ET.fromstring(net.sec_get(url))
            buys = 0.0
            for tx in root.findall(".//nonDerivativeTransaction"):
                if tx.findtext(".//transactionCode") == "P":
                    try:
                        buys += float(tx.findtext(".//transactionShares/value") or 0) * \
                            float(tx.findtext(".//transactionPricePerShare/value") or 0)
                    except ValueError:
                        pass
            return {"name": root.findtext(".//rptOwnerName") or "?", "buys": buys}
        try:
            res = cache.get(f"radar:f4:{accn}", 24 * 365, fetch)
        except Exception:
            continue
        if res["buys"] > 0:
            buyers.add(res["name"])
            total += res["buys"]
    return {"buyers": sorted(buyers), "value": total}
