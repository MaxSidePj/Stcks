"""Media buzz: which stocks are YouTubers, podcasts and TV talking about? (no paid AI needed)

Reads public RSS feeds (YouTube channels, podcasts, CNBC ...) configured in config.json -> "radar" -> "media" and finds
stock mentions in titles and descriptions: "$NVDA", "(NASDAQ: ARGX)", company names, and a list of common names.

How the radar uses it - deliberately NOT as a buy signal:
  * on the dashboard (tab Media) you see who talks about what
  * a stock that suddenly gets a lot of media attention is probably (partly) priced in -> small score penalty
  * every stock mentioned by 2+ sources goes into the track record, so after a few months you can SEE whether
    following the media would have worked
"""
from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET
from datetime import date, timedelta, timezone
from email.utils import parsedate_to_datetime

import cache
from radar import net

DEFAULT_FEEDS = {
    "Stijn Bynens (YouTube)": "https://www.youtube.com/feeds/videos.xml?channel_id=UCMQtBCNn1ywFqC0qMTZPj0Q",
    "De Beursvoyeurs (De Tijd)": "https://www.omnycontent.com/d/playlist/5978613f-cd11-4352-8f26-adb900fa9a58/f3fec9de-1678-4e34-a845-ae54009967b8/8bdcde5b-ac01-4ec5-a7b3-ae54009a8aa4/podcast.rss",
    "De Beurs van Tegenwoordig (De Tijd)": "https://www.omnycontent.com/d/playlist/5978613f-cd11-4352-8f26-adb900fa9a58/9893df4a-18c6-4482-bc64-ade800a0fa7b/96261bbe-434f-460d-85e6-ade800a0fa92/podcast.rss",
    "Thomas Guenter Podcast": "https://anchor.fm/s/df697cd0/podcast/rss",
    "Goldman Sachs Exchanges": "https://feeds.megaphone.fm/GLD9218176758",
    "CNBC (YouTube)": "https://www.youtube.com/feeds/videos.xml?channel_id=UCvJJ_dzjViJCoLf5uKUTwoA",
    "CNBC Television (YouTube)": "https://www.youtube.com/feeds/videos.xml?channel_id=UCrp_UI8XtuYfpiqluWLD7Lw",
    "CNBC Markets": "https://www.cnbc.com/id/20910258/device/rss/rss.html",
    "CNBC Investing": "https://www.cnbc.com/id/15839069/device/rss/rss.html",
    "Goldman Sachs (YouTube)": "https://www.youtube.com/feeds/videos.xml?channel_id=UCyz6-taovlaOkPsPtK4KNEg",
}

# Names people actually say (Dutch and English media) -> ticker. Kept short on purpose: false matches are worse than misses.
ALIASES = {
    "nvidia": "NVDA", "apple": "AAPL", "microsoft": "MSFT", "tesla": "TSLA", "amazon": "AMZN", "alphabet": "GOOGL",
    "google": "GOOGL", "meta platforms": "META", "netflix": "NFLX", "broadcom": "AVGO",
    "palantir": "PLTR", "asml": "ASML", "tsmc": "TSM", "taiwan semiconductor": "TSM", "amd": "AMD", "intel": "INTC",
    "berkshire": "BRK-B", "eli lilly": "LLY", "novo nordisk": "NVO", "argenx": "ARGX", "ab inbev": "BUD",
    "anheuser-busch": "BUD", "coinbase": "COIN", "microstrategy": "MSTR", "salesforce": "CRM", "oracle": "ORCL",
    "uber": "UBER", "shopify": "SHOP", "spotify": "SPOT", "adobe": "ADBE", "costco": "COST", "walmart": "WMT",
    "jpmorgan": "JPM", "goldman sachs": "GS", "visa": "V", "mastercard": "MA", "disney": "DIS", "nike": "NKE",
    "mcdonald's": "MCD", "coca-cola": "KO", "pepsico": "PEP", "exxon": "XOM", "chevron": "CVX", "boeing": "BA",
    "super micro": "SMCI", "arm holdings": "ARM", "snowflake": "SNOW", "crowdstrike": "CRWD",
    "ucb": "UCB.BR", "kbc": "KBC.BR", "solvay": "SOLB.BR", "umicore": "UMI.BR", "sofina": "SOF.BR",
    "ackermans": "ACKB.BR", "lotus bakeries": "LOTB.BR", "d'ieteren": "DIE.BR", "melexis": "MELE.BR",
    "galapagos": "GLPG", "barco": "BAR.BR", "proximus": "PROX.BR", "ageas": "AGS.BR", "gbl": "GBLB.BR",
    "adyen": "ADYEN.AS", "prosus": "PRX.AS", "ing": "INGA.AS", "philips": "PHIA.AS", "heineken": "HEIA.AS",
    "shell": "SHEL", "unilever": "UL", "lvmh": "MC.PA", "hermes": "RMS.PA", "siemens": "SIE.DE",
    "rheinmetall": "RHM.DE", "novartis": "NVS", "nestle": "NESN.SW", "roche": "ROG.SW",
}
TICKER_PATTERNS = [
    re.compile(r"\$([A-Z]{1,5})\b"),                                                    # $NVDA
    re.compile(r"\((?:NASDAQ|NYSE|Nasdaq|NYSE American|AMEX|Euronext)\s*:\s*([A-Z]{1,5})\)"),   # (NASDAQ: ARGX)
]
NOT_TICKERS = {"A", "I", "CEO", "CFO", "USD", "EUR", "ETF", "AI", "IPO", "GDP", "FED", "SEC", "FDA", "USA", "EU", "Q", "AM", "PM"}


BOILERPLATE = re.compile(r"https?://|www\.|subscribe|abonneer|follow|volg ons|podcast|facebook|instagram|twitter|tiktok|"
                         r"linkedin|getty|newsletter|nieuwsbrief|listen on|luister|apple music|spotify|©|copyright|"
                         r"privacy|advertis|sponsor|#\w+", re.I)


def clean(text: str) -> str:
    """Description without channel footers ("Listen on Apple Podcasts / Spotify", "Getty Images", social links)."""
    lines = re.split(r"\n|<br\s*/?>|</p>", text)
    keep = [re.sub(r"<[^>]+>", " ", ln) for ln in lines if ln.strip() and not BOILERPLATE.search(ln)]
    return " ".join(keep)[:1500]


def mentions(text: str, tmap: dict, names: dict[str, dict]) -> set[str]:
    found = {t for rx in TICKER_PATTERNS for t in rx.findall(text) if t not in NOT_TICKERS and t in tmap}
    low = " " + re.sub(r"[^a-z0-9'&\- ]+", " ", text.lower()) + " "
    for alias, t in ALIASES.items():
        if f" {alias} " in low:
            found.add(t)
    for key, co in names.items():                     # long, unambiguous official names ("palantir technologies")
        if f" {key} " in low:
            found.add(co["ticker"])
    return found


def _parse(raw: bytes) -> list[dict]:
    root = ET.fromstring(raw)
    ns = {"a": "http://www.w3.org/2005/Atom", "m": "http://search.yahoo.com/mrss/"}
    items = []
    for e in root.findall("a:entry", ns):                                       # YouTube (Atom)
        items.append({"title": e.findtext("a:title", "", ns), "date": (e.findtext("a:published", "", ns) or "")[:10],
                      "url": (e.find("a:link", ns).get("href") if e.find("a:link", ns) is not None else ""),
                      "text": clean(e.findtext("m:group/m:description", "", ns) or "")})
    for it in root.findall(".//item"):                                          # podcasts / news (RSS)
        try:
            d = parsedate_to_datetime(it.findtext("pubDate")).astimezone(timezone.utc).date().isoformat()
        except Exception:
            d = ""
        items.append({"title": it.findtext("title") or "", "date": d, "url": it.findtext("link") or "",
                      "text": clean(it.findtext("description") or "")})
    return items


def scan(cfg: dict, today: date, tmap: dict, names: dict, log) -> dict:
    """{"items": [...], "by_ticker": {ticker: {"n": .., "sources": [...], "titles": [...]}}} over the last N days."""
    feeds = cfg.get("media") or DEFAULT_FEEDS
    since = (today - timedelta(days=cfg.get("media_days", 14))).isoformat()
    items, by_t = [], {}
    for source, url in feeds.items():
        try:
            got = cache.get(f"radar:media:{url}", 3, lambda: _parse(net.get(url, timeout=30)))
        except Exception as ex:
            log(f"Media feed {source} unavailable: {ex}")
            continue
        time.sleep(0.2)
        own = mentions(source, tmap, names)
        for it in got:
            if it["date"] and it["date"] < since:
                continue
            # a channel talking about itself (Goldman Sachs on Goldman Sachs) is not a stock tip
            ts = sorted(t for t in mentions(f"{it['title']} {it['text']}", tmap, names) if t not in own)
            if not ts:
                continue
            items.append({"source": source, "title": it["title"], "url": it["url"], "date": it["date"], "tickers": ts})
            for t in ts:
                e = by_t.setdefault(t, {"n": 0, "sources": [], "titles": []})
                e["n"] += 1
                if source not in e["sources"]:
                    e["sources"].append(source)
                if len(e["titles"]) < 5:
                    e["titles"].append({"s": source, "t": it["title"], "u": it["url"], "d": it["date"]})
    items.sort(key=lambda i: i["date"], reverse=True)
    return {"items": items[:200], "by_ticker": by_t, "feeds": list(feeds)}
