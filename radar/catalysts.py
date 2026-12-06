"""Catalyst detection in fresh SEC filings (8-K / 6-K press releases).

Every rule = an exact-phrase full-text search over the whole market + a sentence filter.
A catalyst is only kept when the sentence also names a *future* date window
(except M&A / designation signals, which are news in themselves).
"""
from __future__ import annotations

import re
from datetime import date

from radar import dates, sec

KINDS = {
    "fda": "FDA-beslissing (PDUFA)",
    "adcom": "FDA advisory committee",
    "readout": "Studieresultaten verwacht",
    "eu": "EU-goedkeuring (CHMP/EC)",
    "ma": "Overname / strategische review",
    "designation": "FDA-versnelling (BTD/Priority/Fast Track)",
    "trial": "Fase 3 afgerond / bijna af",
    "news": "Nieuws-catalyst",
}
# how strongly each kind historically moves a (small/mid-cap) stock
WEIGHT = {"fda": 34, "adcom": 30, "readout": 30, "ma": 32, "eu": 22, "trial": 20, "designation": 14, "news": 12}

FUTURE = r"\b(expect|expected|expects|anticipat\w*|plan(?:s|ned)?|on track|will|scheduled|set|target(?:ed|ing)?|guid\w*|upcoming|slated)\b"
RULES = [
    # kind, EDGAR full-text query, sentence regex, needs future date
    ("fda", '"PDUFA"', r"PDUFA|target action date|goal date", True),
    ("fda", '"target action date"', r"target action date|goal date", True),
    ("adcom", '"advisory committee meeting"', r"advisory committee", True),
    ("readout", '"topline data"', r"top-?line", True),
    ("readout", '"topline results"', r"top-?line", True),
    ("readout", '"data readout"', r"read-?out", True),
    ("readout", '"interim analysis"', r"interim analysis", True),
    ("eu", '"CHMP"', r"CHMP|European Commission|marketing authori[sz]ation", True),
    ("ma", '"strategic alternatives"', r"strategic alternatives|strategic review", False),
    ("ma", '"unsolicited proposal"', r"unsolicited|non-binding|proposal to acquire", False),
    ("ma", '"non-binding proposal"', r"non-binding|proposal to acquire", False),
    ("designation", '"Breakthrough Therapy designation"', r"Breakthrough Therapy", False),
    ("designation", '"Priority Review"', r"Priority Review", False),
]
# sentences that mean the catalyst is already public & priced (deal signed, approval granted ...)
DONE = {
    "ma": r"definitive (merger )?agreement|tender offer|completed (the|its) (acquisition|merger)|terminat\w+ (the|its) (review|process)|concluded (its|the) (strategic )?review",
}
BOILERPLATE = r"forward-looking|safe harbor|risks? (and|related to|associated)|uncertaint|no assurance|could differ materially|may not be able"
# "strategic alternatives" at a cash-burning shell = reverse merger / wind-down, not a takeover premium
DISTRESS = r"wind[- ]?down|dissolution|liquidat|reverse merger|suspen(d|sion)|ceas(e|ed|ing) (operations|development)|workforce reduction|cash preservation|delist"
HEADER = re.compile(r"^.{0,160}?\S+\.html?\s+(?:EX-\d+\.\d+\s+)?(?:Document\s+|EdgarFiling\s+)*(?:EXHIBIT|Exhibit)\s+\d+\.\d+\s*", re.S)
APPROVED_KINDS = {"fda", "adcom", "eu", "designation"}
APPROVED = r"\b(approved|granted (marketing )?approval|complete response letter|issued a CRL)\b"
CONDITIONAL = r"\b(if approved|potential(ly)? (be )?approved|upon approval|not yet approved|has not been approved|previously approved|first approved)\b"


def scan(cfg: dict, today: date, log) -> list[dict]:
    jobs = []
    for kind, query, sent_rx, needs_date in RULES:
        try:
            hits = sec.search(query, cfg["forms"], cfg["lookback_days"], page_limit=cfg["pages_per_query"])
        except Exception as ex:
            log(f"SEC search {query} failed: {ex}")
            continue
        jobs += [(h, kind, sent_rx, needs_date) for h in hits]
    jobs.sort(key=lambda j: j[0]["filed"] or "", reverse=True)  # newest first, all rules interleaved
    out = []
    for h, kind, sent_rx, needs_date in jobs:
        if sec.FETCHED[0] >= cfg["max_docs_per_run"]:
            log("SEC document budget reached for this run (older filings follow next run; cached docs are free).")
            break
        try:
            sents = sec.snippets(h["url"], sent_rx)
        except Exception:
            continue
        out.extend(from_sentences(kind, sents, h, today, needs_date, cfg["horizon_days"], sent_rx))
    return out


def from_sentences(kind: str, sents: list[str], h: dict, today: date, needs_date: bool, horizon: int,
                   sent_rx: str = ".") -> list[dict]:
    found = []
    if kind == "ma" and any(re.search(DONE["ma"], s, re.I) for s in sents):
        return []  # deal already signed -> premium already in the price
    for s in sents:
        m = re.search(sent_rx, s, re.I)
        kpos = m.start() if m else 0
        # slide decks / tables come through as one long "sentence": only look near the keyword
        lo = max(0, kpos - 220)
        part = s[lo:kpos + 260]
        if re.search(BOILERPLATE, part, re.I):
            continue
        if kind == "ma" and re.search(DISTRESS, s, re.I):
            continue
        if kind in ("readout", "eu", "adcom") and not re.search(FUTURE, part, re.I):
            continue
        if kind in APPROVED_KINDS and re.search(APPROVED, part, re.I) and not re.search(CONDITIONAL, part, re.I):
            continue  # already approved / rejected: the event is behind us
        ws = dates.windows(part, today, horizon) if kind != "ma" else []  # dates near M&A text are rarely the event
        if needs_date and not ws:
            continue
        k = kind
        if kind == "designation" and ws and re.search(r"PDUFA|action date", part, re.I):
            k = "fda"
        # the date closest to the keyword (prefer the one after it: "PDUFA date of Sep 17, 2027")
        w = min(ws, key=lambda w: abs(w["pos"] + lo - kpos) + (0 if w["pos"] + lo >= kpos else 60)) if ws else None
        found.append({"ticker": h["ticker"], "cik": h["cik"], "name": h["name"], "kind": k,
                      "window": {kk: w[kk] for kk in ("start", "end", "text", "exact")} if w else None,
                      "evidence": ("…" if lo and not HEADER.match(part) else "") + HEADER.sub("", part).strip() + ("…" if kpos + 260 < len(s) else ""),
                      "source": "SEC " + (h["form"] or ""), "url": h["url"], "seen": h["filed"]})
        if len(found) >= 3:
            break
    return found


def watchlist_scan(cik: int, ticker: str, name: str, cfg: dict, today: date) -> list[dict]:
    """One combined query for a watchlist company's own filings (longer lookback)."""
    import json
    import urllib.parse
    import cache
    from radar import net
    from datetime import timedelta
    q = " OR ".join(sorted({r[1] for r in RULES}))
    params = {"q": q, "ciks": f"{cik:010d}", "forms": cfg["forms"], "dateRange": "custom",
              "startdt": (today - timedelta(days=200)).isoformat(), "enddt": today.isoformat()}
    url = "https://efts.sec.gov/LATEST/search-index?" + urllib.parse.urlencode(params)
    data = cache.get(f"radar:efts:{url}", 6, lambda: json.loads(net.sec_get(url)))
    out = []
    pattern = "|".join(f"(?:{r[2]})" for r in RULES)
    for hit in data.get("hits", {}).get("hits", [])[:25]:
        src = hit.get("_source", {})
        adsh, _, fname = hit.get("_id", "").partition(":")
        h = {"ticker": ticker, "cik": cik, "name": name, "form": src.get("form"), "filed": src.get("file_date"),
             "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{adsh.replace('-', '')}/{fname}"}
        try:
            sents = sec.snippets(h["url"], pattern)
        except Exception:
            continue
        for kind, _, sent_rx, needs_date in RULES:
            out.extend(from_sentences(kind, [s for s in sents if re.search(sent_rx, s, re.I)], h, today, needs_date,
                                      cfg["horizon_days"], sent_rx))
    return out
