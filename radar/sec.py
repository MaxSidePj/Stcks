"""SEC EDGAR: full-text search over fresh filings, document snippets, shares outstanding, insider buys."""
from __future__ import annotations

import html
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


# Healthcare specialist funds: when they build a 5%+ stake it is a strong "smart money" signal.
SPECIALISTS = ("ra capital", "baker bros", "perceptive", "deerfield", "rtw invest", "venbio", "avoro", "orbimed",
               "fairmount", "cormorant", "commodore capital", "biotechnology value", "bvf", "vivo capital", "ecor1",
               "boxer capital", "suvretta", "logos global", "great point", "frazier", "vida ventures", "tcg crossover",
               "paradigm biocapital", "janus henderson", "farallon", "redmile", "samsara", "soleus", "adage capital",
               "rock springs", "casdin", "acuta", "nextech", "foresite", "decheng", "point72", "eventide", "polar capital",
               "duquesne", "druckenmiller")
# index / passive giants: their 5% filings are mechanical and say nothing about an upcoming event
PASSIVE = ("blackrock", "vanguard", "state street", "geode", "invesco", "dimensional", "northern trust", "schwab",
           "fmr", "fidelity", "t. rowe", "capital research", "capital world", "wellington", "jpmorgan", "morgan stanley",
           "goldman sachs", "ubs", "norges", "legal & general", "price associates")
HOLDER_FORMS = {"SCHEDULE 13D", "SCHEDULE 13D/A", "SCHEDULE 13G", "SCHEDULE 13G/A"}  # structured XML (since Dec 2024)


def _holder_doc(cik: int, accn: str) -> dict:
    url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accn.replace('-', '')}/primary_doc.xml"

    def fetch():
        x = net.sec_get(url).decode("utf-8", "replace")
        name = re.search(r"<reportingPersonName>([^<]+)", x)
        pcts = [float(p) for p in re.findall(r"<(?:classPercent|percentOfClass)>\s*([\d.]+)", x)]
        filer = re.search(r"<filerCredentials>\s*<cik>(\d+)", x)
        issuer = re.search(r"<issuerCik>\s*(\d+)", x, re.I)  # 13G: issuerCik, 13D: issuerCIK
        ptype = re.search(r"<typeOfReportingPerson>\s*([A-Z]{2})", x)
        return {"name": html.unescape(name[1].strip()) if name else "?", "pct": max(pcts) if pcts else None,
                "filer": filer[1] if filer else accn[:10], "issuer": int(issuer[1]) if issuer else None,
                "person": ptype[1] if ptype else ""}
    return cache.get(f"radar:13dg4:{accn}", 24 * 365, fetch)


def holder_events(rows: list[dict], since: str) -> list[dict]:
    """rows: this company's 13D/13G filings, newest first -> one event per holder that really changed."""
    events, seen = [], set()
    for j, row in enumerate(rows):
        if row["date"] < since or row["pct"] is None or row["name"] in seen:
            continue
        prev = next((p for p in rows[j + 1:] if p["filer"] == row["filer"] and p["pct"] is not None), None)
        delta = row["pct"] - prev["pct"] if prev else None
        if prev and abs(delta) < 0.5:
            continue                                     # routine re-filing, no real change
        seen.add(row["name"])
        kind = "exit" if row["pct"] < 5 or (delta is not None and delta <= -1) else \
            "new" if prev is None and not row["form"].endswith("/A") else "up" if (delta or 0) > 0 else "update"
        low = row["name"].lower()
        individual = row.get("person") == "IN"
        events.append({"name": row["name"], "pct": row["pct"], "delta": round(delta, 1) if delta is not None else None,
                       "kind": kind, "activist": "13D" in row["form"] and not individual, "individual": individual,
                       "date": row["date"], "specialist": any(s in low for s in SPECIALISTS),
                       "passive": any(s in low for s in PASSIVE)})
    return events


def big_holders(cik: int, days: int = 120) -> dict:
    """New / growing / shrinking 5%+ holders (Schedule 13D = activist intent, 13G = passive) in the last `days`."""
    try:
        sub = cache.get(f"radar:sub:{cik}", 12,
                        lambda: json.loads(net.sec_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")))
    except Exception:
        return {"events": []}
    r = sub.get("filings", {}).get("recent", {})
    year_ago = (date.today() - timedelta(days=365)).isoformat()
    rows = []
    for i, form in enumerate(r.get("form", [])):
        if r["filingDate"][i] < year_ago or len(rows) >= 14:
            break
        if form in HOLDER_FORMS:
            try:
                d = _holder_doc(cik, r["accessionNumber"][i])
            except Exception:
                continue
            if d.get("issuer") not in (None, cik):
                continue  # a stake this company holds in ANOTHER company
            rows.append({**d, "form": form, "date": r["filingDate"][i]})
    return {"events": holder_events(rows, (date.today() - timedelta(days=days)).isoformat())}
