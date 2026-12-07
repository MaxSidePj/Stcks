"""Google News RSS: market-wide catalyst headlines + per-company attention (how loud is the story already?)."""
from __future__ import annotations

import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import date, timezone
from email.utils import parsedate_to_datetime

import cache
from radar import dates, net, sec

MARKET_QUERIES = [
    '"PDUFA date"', '"PDUFA" FDA decision', '"topline data" expected', '"topline results" expected 2027',
    '"phase 3" readout expected', '"strategic alternatives" shares', '"takeover interest" OR "takeover approach"',
    '"exploring a sale" OR "explore a sale"', '"Breakthrough Therapy Designation"', '"CHMP" positive opinion expected',
    '"FDA advisory committee" meeting', '"acquisition target" biotech',
]
TICKER_RX = re.compile(r"\((?:NASDAQ|NYSE|NYSE AMERICAN|NYSEAMERICAN|Nasdaq|NasdaqGS|NasdaqGM|NYSE MKT|AMEX|OTCQX|OTCQB)\s*:\s*([A-Z]{1,5}(?:\.[A-Z])?)\)")
CLASSIFY = [
    ("ma", r"takeover|acquire|acquisition|buyout|bid for|strategic alternatives|exploring (a )?sale|go(ing)? private|approach(ed)?"),
    ("fda", r"PDUFA|FDA (decision|approval decision|action date)"),
    ("adcom", r"advisory committee|adcom"),
    ("readout", r"top-?line|readout|phase (3|iii) (data|results)"),
    ("eu", r"CHMP|European Commission"),
    ("designation", r"breakthrough therapy|priority review|fast track"),
]
# headline says the event already happened -> catalyst is (partly) priced in / resolved
RESOLVED = {
    "fda": r"FDA approv(es|al of|ed)|receives? (FDA )?approval|complete response letter|\bCRL\b",
    "readout": r"(announces?|reports?|unveils?|positive|negative|met|meets|misses|failed) .{0,40}(top-?line|phase (3|iii)|primary endpoint)",
    "trial": r"(announces?|reports?|positive|negative|met|meets|misses|failed) .{0,40}(top-?line|phase (3|iii)|primary endpoint)",
    "ma": r"(to be acquired|agrees? to (be )?(buy|acquire|sell)|definitive agreement|completes? (acquisition|merger))",
    "eu": r"European Commission approv|EC approv|CHMP (adopts|issues) positive",
    "adcom": r"(panel|committee) (votes?|backs|recommends|rejects)",
}
NEG = r"\b(investigation|lawsuit|fraud|short seller|downgrade[sd]?|cuts? guidance|halt|clinical hold|delay(s|ed)?|misses|plunges?|offering|dilut)\w*"


def rss_url(query: str, window: str | None) -> str:
    return "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": f"{query} when:{window}" if window else query, "hl": "en-US", "gl": "US", "ceid": "US:en"})


def is_cached(query: str, window: str | None, ttl_hours: float) -> bool:
    """True when rss() would answer from the disk cache (no network request)."""
    return cache.is_fresh(f"radar:news:{rss_url(query, window)}", ttl_hours)


def rss(query: str, window: str | None = "14d", limit: int = 60, ttl_hours: float = 3) -> list[dict]:
    """Google News search. window=None: no `when:` filter (use after:/before: inside the query for history)."""
    url = rss_url(query, window)

    def fetch():
        raw = net.get(url, timeout=30)
        time.sleep(0.4)                     # be polite; only after a real request
        root = ET.fromstring(raw)
        items = []
        for it in root.findall(".//item")[:limit]:
            try:
                when = parsedate_to_datetime(it.findtext("pubDate")).astimezone(timezone.utc).date().isoformat()
            except Exception:
                when = ""
            src = it.find("source")
            items.append({"title": it.findtext("title") or "", "url": it.findtext("link") or "", "date": when,
                          "source": src.text if src is not None else ""})
        return items
    return cache.get(f"radar:news:{url}", ttl_hours, fetch)


def market_scan(today: date, tmap: dict, multi_word_names: dict[str, dict], log) -> list[dict]:
    """Catalyst headlines across the whole market, linked to listed companies by ticker or full name."""
    out, seen = [], set()
    for q in MARKET_QUERIES:
        try:
            items = rss(q, "4d")
        except Exception as ex:
            log(f"News scan '{q}' failed: {ex}")
            continue
        for it in items:
            title = it["title"]
            if title in seen:
                continue
            seen.add(title)
            cos = [tmap[t] for t in TICKER_RX.findall(title) if t in tmap]
            if not cos:
                low = " " + re.sub(r"[^a-z0-9 ]+", " ", title.lower()) + " "
                cos = [v for k, v in multi_word_names.items() if f" {k} " in low][:2]
            if not cos:
                continue
            kind = next((k for k, rx in CLASSIFY if re.search(rx, title, re.I)), "news")
            if kind in RESOLVED and re.search(RESOLVED[kind], title, re.I):
                continue  # already happened: not an early signal anymore
            ws = dates.windows(title, today)
            for co in cos:
                out.append({"ticker": co["ticker"], "cik": co["cik"], "name": co["name"],
                            "kind": kind if (ws or kind in ("ma", "designation")) else "news",
                            "window": {k: ws[-1][k] for k in ("start", "end", "text", "exact")} if ws else None,
                            "evidence": title, "source": f"Nieuws · {it['source']}".strip(" ·"), "url": it["url"],
                            "seen": it["date"]})
    return out


def company(name: str, ticker: str) -> dict:
    """Recent headlines about one company: attention level and whether events already resolved."""
    short = sec.norm_name(name, keep_sector_words=True) or name
    q = f'"{short}"' + (f' OR "{ticker}"' if len(ticker) >= 3 else "")
    try:
        items = rss(q, "30d", 100)
    except Exception:
        return {"items": [], "n30": 0, "n7": 0, "neg": 0}
    items = [i for i in items if not re.search(r"stock price|price target|chart|stock quote|share price today", i["title"], re.I)]
    today = date.today().isoformat()
    n7 = sum(1 for i in items if i["date"] and (date.fromisoformat(today) - date.fromisoformat(i["date"])).days <= 7)
    return {"items": items[:12], "n30": len(items), "n7": n7,
            "neg": sum(1 for i in items[:20] if re.search(NEG, i["title"], re.I)),
            "link": "https://news.google.com/search?" + urllib.parse.urlencode({"q": short, "hl": "en-US"})}


def resolved(kind: str, since: str | None, items: list[dict]) -> dict | None:
    """First headline after the catalyst was spotted that says it already happened."""
    rx = RESOLVED.get(kind)
    if not rx:
        return None
    for i in items:
        if re.search(rx, i["title"], re.I) and (not since or (i["date"] or "") >= since):
            return i
    return None
