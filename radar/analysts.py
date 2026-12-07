"""Analyst ratings tracker (in the spirit of WallStreetZen / TipRanks), built on free sources only.

Sources (all optional except Google News, none paid):
- Google News RSS (no key). Searched in several ways, so as many ratings as possible are caught:
  * per followed/pinned analyst (with and without firm: "Mark Miller Sticks to His Buy Rating for Agilysys (AGYS)"),
  * market-wide ("price target raised", "upgraded to strong buy", "top pick", "conviction list", ...),
  * per research firm (all ~55 firms in FIRMS), and per (firm, ticker) that a followed analyst covers,
  * per site that writes one headline per analyst call (TipRanks, TheFly, MarketBeat, Benzinga, ...): this is how
    analysts that nobody told us about are discovered,
  * per popular / often-rated stock ("NVDA price target"), rotating,
  * history: after:/before: windows going back `analyst_backfill_years`, newest first, a batch per run
    (per analyst, per (firm, stock), the site sweeps per month and the popular stocks per quarter).
  Cached searches are free; only real requests count against `analyst_news_per_run`.
- Financial Modeling Prep (free key in secret FMP_API_KEY): price-target news *with analyst names*, firm grade history,
  and the market-wide "latest" feeds.
- Finnhub (free key in secret FINNHUB_API_KEY): upgrade/downgrade history per ticker (firm level).
- analyst_ratings.csv in the repo root: ratings you add by hand (old or new).

Everything is stored in state/analysts.json (committed by the workflow), so the history keeps growing run after run.

A rating without an analyst name (most headlines only name the firm) is attributed to a known analyst when that
analyst is known to cover the ticker at that firm ("via firm").

Measured here, not copied:
- direction: price on the rating day vs 12 months later (or today), in the rating's direction, and vs SPY;
- Strong Buy / Strong Sell calls separately (the conviction calls);
- price targets: implied upside on the day, whether the target was reached within 12 months and how fast,
  and how far off it was after 12 months. Targets are corrected for stock splits;
- a follow-the-signals portfolio per analyst: equal weight in every current call (long on Buy, short on Sell, Hold =
  cash, a call expires after 12 months), compared with simply holding the S&P 500.
"""
from __future__ import annotations

import bisect
import csv
import json
import os
import re
import time
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from radar import net, news, prices, sec

# ---------------------------------------------------------------------------------------------------------------------
# Who to follow. Override / extend in config.json -> radar -> analysts:
#   "Name": {"firms": ["Firm", ...], "tickers": ["AAA", ...], "sector": "...", "aka": ["Nickname Lastname"]}
# firms may also be {"Firm": ["since YYYY-MM-DD", "until YYYY-MM-DD"]} when someone switched firms.
# tickers are optional seeds: coverage is also learned automatically from headlines and FMP.
# config.json -> radar -> analysts_pinned: ["Name", "Name (Firm)"]: always shown on top of the first tab,
# and followed (data collected) even when not in `analysts`.
DEFAULT_ANALYSTS = {
    "Mark Miller": {"firms": ["Benchmark"], "sector": "Software / tech"},
    "Asiya Merchant": {"firms": ["Citi"], "sector": "IT hardware",
                       "tickers": ["DELL", "HPQ", "HPE", "NTAP", "WDC", "STX", "SNDK"]},
    "Harsh Kumar": {"firms": ["Piper Sandler", "BMO Capital"], "sector": "Semiconductors", "tickers": ["NVDA", "AMD"]},
    "Quinn Bolton": {"firms": ["Needham"], "sector": "Semiconductors"},
    "Vivek Arya": {"firms": ["BofA"], "sector": "Semiconductors"},
    "Christopher Rolland": {"firms": ["Susquehanna"], "sector": "Semiconductors", "aka": ["Chris Rolland"]},
    "Ruben Roy": {"firms": ["Stifel"], "sector": "Semiconductors / tech"},
    "Timothy Arcuri": {"firms": ["UBS"], "sector": "Semiconductors", "aka": ["Tim Arcuri"]},
    "Joseph Moore": {"firms": ["Morgan Stanley"], "sector": "Semiconductors", "aka": ["Joe Moore"]},
    "Blayne Curtis": {"firms": ["Jefferies", "Barclays"], "sector": "Semiconductors"},
    "Tim Long": {"firms": ["Barclays"], "sector": "IT hardware / networking"},
    "Erik Woodring": {"firms": ["Morgan Stanley"], "sector": "IT hardware"},
    "Nehal Chokshi": {"firms": ["Northland"], "sector": "Tech"},
    "Krish Sankar": {"firms": ["TD Cowen"], "sector": "Semiconductors"},
    "Gil Luria": {"firms": ["D.A. Davidson"], "sector": "Software / tech"},
    "Kevin Cassidy": {"firms": ["Rosenblatt"], "sector": "Semiconductors"},
    "Richard Shannon": {"firms": ["Craig-Hallum"], "sector": "Tech"},
    "John Vinh": {"firms": ["KeyBanc"], "sector": "Semiconductors"},
}

DEFAULTS = {
    "analysts": DEFAULT_ANALYSTS,
    "analysts_pinned": [],               # names always shown on top (and followed), e.g. ["Jane Doe (Wedbush)"]
    "analyst_backfill_years": 5,         # how far back to search headlines
    "analyst_backfill_per_run": 260,     # historical Google News windows per run (then they are marked done)
    "analyst_news_per_run": 540,         # real Google News requests per run (cached searches are free)
    "analyst_pair_queries_per_run": 60,  # recent (firm, ticker) searches per run (rotating)
    "analyst_stock_queries_per_run": 70, # recent per-stock searches per run (rotating over popular + often-rated stocks)
    "analyst_seconds": 1260,             # time budget for collecting (prices get 7 extra minutes)
    "analyst_max_price_tickers": 700,    # long price histories fetched per run (cached ~1 day)
    "analyst_api_per_day": 220,          # FMP free plan: 250 calls/day
    "analyst_min_ratings": 3,            # ranked from this many measurable ratings
    "analyst_discover_min": 3,           # show auto-discovered analysts from this many named ratings
    "analyst_auto_follow_min": 4,        # discovered analysts with this many named ratings are also searched ...
    "analyst_auto_follow_max": 120,      # ... at most this many of them (best performers first)
    "analyst_top_n": 30,                 # "top analysts": the best this many by score ...
    "analyst_top_score": 60,             # ... or anyone with at least this score (pinned always count)
    "analyst_top_fast": 50,              # top analysts searched every run with a 2-day window (fresh signals)
    "analyst_push_top": True,            # push bullish calls of top analysts (also when not followed) + clusters
    "analyst_push": True,                # ntfy push for new ratings of followed analysts
}

# ---------------------------------------------------------------------------------------------------------------------
# Firms: canonical name -> aliases as they appear in headlines (matched case-sensitively, longest first).
FIRMS = {
    "Benchmark": ["The Benchmark Company", "Benchmark Company", "Benchmark Co.", "Benchmark Co", "Benchmark"],
    "Citi": ["Citigroup", "Citi Research", "Citi"],
    "Piper Sandler": ["Piper Sandler", "Piper"],
    "BMO Capital": ["BMO Capital Markets", "BMO Capital", "BMO"],
    "Needham": ["Needham & Company", "Needham & Co.", "Needham"],
    "BofA": ["Bank of America Securities", "BofA Securities", "BofA Global Research", "Bank of America", "BofA"],
    "Susquehanna": ["Susquehanna Financial Group", "Susquehanna"],
    "Stifel": ["Stifel Nicolaus", "Stifel"],
    "Barclays": ["Barclays"],
    "Northland": ["Northland Capital Markets", "Northland Securities", "Northland"],
    "TD Cowen": ["TD Cowen", "Cowen"],
    "Morgan Stanley": ["Morgan Stanley"],
    "UBS": ["UBS"],
    "Jefferies": ["Jefferies"],
    "D.A. Davidson": ["D.A. Davidson", "DA Davidson", "D. A. Davidson"],
    "Rosenblatt": ["Rosenblatt Securities", "Rosenblatt"],
    "Craig-Hallum": ["Craig-Hallum", "Craig Hallum"],
    "KeyBanc": ["KeyBanc Capital Markets", "KeyBanc"],
    "Goldman Sachs": ["Goldman Sachs", "Goldman"],
    "JPMorgan": ["J.P. Morgan", "JPMorgan", "JP Morgan"],
    "Wells Fargo": ["Wells Fargo"],
    "Evercore ISI": ["Evercore ISI", "Evercore"],
    "Bernstein": ["Bernstein SocGen", "AllianceBernstein", "Bernstein"],
    "Mizuho": ["Mizuho"],
    "Raymond James": ["Raymond James"],
    "Oppenheimer": ["Oppenheimer"],
    "Truist": ["Truist Securities", "Truist"],
    "Wedbush": ["Wedbush"],
    "Loop Capital": ["Loop Capital"],
    "Cantor Fitzgerald": ["Cantor Fitzgerald", "Cantor"],
    "Deutsche Bank": ["Deutsche Bank"],
    "HSBC": ["HSBC"],
    "Macquarie": ["Macquarie"],
    "Baird": ["Robert W. Baird", "Baird"],
    "William Blair": ["William Blair"],
    "RBC Capital": ["RBC Capital Markets", "RBC Capital", "RBC"],
    "Canaccord Genuity": ["Canaccord Genuity", "Canaccord"],
    "B. Riley": ["B. Riley Securities", "B. Riley", "B Riley"],
    "Roth": ["Roth Capital", "Roth MKM"],
    "Wolfe Research": ["Wolfe Research", "Wolfe"],
    "Melius": ["Melius Research", "Melius"],
    "Guggenheim": ["Guggenheim"],
    "Nomura": ["Nomura Instinet", "Nomura"],
    "Argus": ["Argus Research", "Argus"],
    "H.C. Wainwright": ["H.C. Wainwright", "HC Wainwright"],
    "Lake Street": ["Lake Street Capital", "Lake Street"],
    "Seaport": ["Seaport Research", "Seaport Global"],
    "BNP Paribas Exane": ["BNP Paribas Exane", "BNP Paribas", "Exane"],
    "Redburn": ["Rothschild & Co Redburn", "Redburn"],
    "Leerink": ["Leerink Partners", "SVB Leerink", "Leerink"],
    "Citizens JMP": ["Citizens JMP", "JMP Securities"],
    "Scotiabank": ["Scotiabank"],
    "Telsey": ["Telsey Advisory", "Telsey"],
    "Maxim": ["Maxim Group"],
    "Arete": ["Arete Research"],
    "Summit Insights": ["Summit Insights"],
}
# a firm that is itself the subject of the headline ("Citigroup (NYSE:C) target raised at Morgan Stanley")
FIRM_TICKERS = {"Citi": "C", "Goldman Sachs": "GS", "Morgan Stanley": "MS", "JPMorgan": "JPM", "Wells Fargo": "WFC",
                "BofA": "BAC", "Raymond James": "RJF", "Stifel": "SF", "Jefferies": "JEF", "Piper Sandler": "PIPR",
                "Evercore ISI": "EVR", "UBS": "UBS", "Deutsche Bank": "DB", "BMO Capital": "BMO", "HSBC": "HSBC",
                "Barclays": "BCS", "RBC Capital": "RY", "TD Cowen": "TD", "Truist": "TFC", "KeyBanc": "KEY",
                "B. Riley": "RILY", "Oppenheimer": "OPY", "Scotiabank": "BNS", "Mizuho": "MFG", "Nomura": "NMR"}
_ALIAS = {a: canon for canon, al in FIRMS.items() for a in al}
_FIRM_RX = re.compile(r"(?<![A-Za-z])(" + "|".join(re.escape(a) for a in sorted(_ALIAS, key=len, reverse=True)) +
                      r")(?![A-Za-z])(?! Electronics| Capital Holdings| Bancorp| Financial Corp)")

# Ratings: code -> label. Strong words count anywhere; weak words only right after "to"/"a"/"at" or before "rating".
LABEL = {"SB": "Strong Buy", "B": "Buy", "H": "Hold", "S": "Sell", "SS": "Strong Sell"}
DIRECTION = {"SB": 1, "B": 1, "H": 0, "S": -1, "SS": -1}
STRONG = ("SB", "SS")
_STRONG = [
    ("SB", r"strong[ -]buy|conviction (?:buy )?list|conviction buy|top pick|focus list|fresh pick|best idea"),
    ("SS", r"strong[ -]sell"),
    ("B", r"(?:market |sector )?outperform|overweight|accumulate|speculative buy|buy(?![- ]side|back)"),
    ("S", r"(?:market |sector )?underperform|underweight|sell(?![- ]side|[- ]off)"),
    ("H", r"equal[ -]weight|market perform|sector perform|peer perform|sector weight|in[ -]line|neutral|hold"),
]
_WEAK = [("B", r"add|positive"), ("S", r"reduce|negative"), ("H", r"mixed")]
_RATING_ANY = "|".join(p for _, p in _STRONG)
_RATING_ALL = "|".join(p for _, p in _STRONG + _WEAK)
_ACTIONS = [
    ("up", r"\bupgrad\w*"),
    ("down", r"\bdowngrad\w*"),
    ("init", r"\binitiat\w*|\b(?:starts?|begins?|launch\w*|assum\w*|resum\w*|picks? up) (?:coverage|at)\b|"
             r"\bcoverage (?:initiated|started|launched|begun|assumed)"),
    ("main", r"\breiterat\w*|\bmaintain\w*|\breaffirm\w*|\bkeeps?\b|\bsticks? (?:to|with)\b|\bremains?\b|\bstays?\b|"
             r"\brepeats?\b|\bconfirm\w*|\bbacks?\b|\bholds? (?:its|a|an)\b|\bretains?\b|\badds?\b|\bnames?\b"),
]
_PT_RX = re.compile(r"price target|target price|\bPT\b|price objective|\btarget\b(?= (?:to|of|at|from|on) \$)", re.I)
_TICKER_RX = re.compile(
    r"\((?:(?:NASDAQ|NYSE|NYSE American|NYSEAMERICAN|NYSE MKT|NYSEMKT|AMEX|Nasdaq|NasdaqGS|NasdaqGM|NasdaqCM|OTCQX|OTCQB|"
    r"OTC|BATS|CBOE)\s*:\s*)?\$?([A-Z]{1,5}(?:\.[A-Z])?)(?:\.US)?\)|\b(?:NASDAQ|NYSE|Nasdaq):\s?([A-Z]{1,5})\b|"
    r"\$([A-Z]{2,5})\b")
_NOT_TICKERS = {"AI", "CEO", "CFO", "EPS", "PT", "US", "USA", "IPO", "ETF", "FDA", "GDP", "EV", "UK", "EU", "PE", "IT",
                "AM", "PM", "ET", "Q", "A", "I", "AND", "THE", "TOP", "NEW", "BUY", "SELL", "HOLD", "SEC", "CNBC"}
_STOP = {
    "stock", "stocks", "shares", "share", "price", "target", "rating", "ratings", "analyst", "analysts", "upgrade",
    "downgrade", "upgrades", "downgrades", "buy", "sell", "hold", "neutral", "outperform", "overweight", "remains",
    "maintains", "reiterates", "raises", "lowers", "cuts", "sees", "says", "top", "best", "strong", "market", "wall",
    "street", "bank", "capital", "securities", "research", "partners", "global", "first", "united", "american", "new",
    "general", "international", "national", "energy", "one", "data", "digital", "company", "trust", "group",
    "financial", "royal", "core", "why", "how", "what", "this", "these", "here", "after", "ahead", "earnings",
    "quarter", "results", "guidance", "chip", "chips", "tech", "technology", "software", "cloud", "china", "its",
    "their", "higher", "lower", "coverage", "initiates", "initiated", "pick", "picks", "rated", "sector", "perform",
    "weight", "equal", "peer", "with", "from", "names", "boost", "boosts", "lifts", "trims", "hikes", "sticks",
    "keeps", "backs", "upside", "growth", "value", "power", "trade", "deal", "five", "three", "two", "big", "next",
    "nasdaq", "nyse", "dow", "s&p", "inc", "corp", "about", "could", "will", "into", "over", "under", "still",
    "conviction", "focus", "list", "fresh", "idea", "his", "her",
}
_LEAD_VERBS = (r"Remains|Maintains|Reiterates|Sticks|Keeps|Stays|Upgrades|Downgrades|Initiates|Assigns|Gives|Raises|"
               r"Lowers|Cuts|Boosts|Reaffirms|Starts|Lifts|Trims|Hikes|Is Bullish|Is Bearish|Bullish|Bearish|Names")

# Market-wide searches (any firm): catches ratings on stocks nobody told us to watch.
MARKET_SWEEPS = [
    '"price target" raised', '"price target" lowered', '"price target" cut', '"price target" boosted',
    'upgraded to "buy"', 'downgraded to "sell"', 'upgrades to "outperform"', 'downgrades to "underperform"',
    'upgrades to "overweight"', 'downgrades to "underweight"', '"strong buy" upgrade', '"strong buy" rating analyst',
    '"strong sell" analyst', '"initiates coverage"', '"top pick" analyst', '"conviction list"',
    'reiterates "buy" rating', 'reiterates "outperform"', 'maintains "overweight"', '"remains a buy on"',
    '"sticks to its buy rating"', '"remains a sell on"', '"remains a hold on"',
]

# Sites that publish one headline per analyst call, usually with the analyst's name ("Needham's Quinn Bolton ...",
# "X Remains a Buy on Y"). Searched recently every run and month by month for the history: the discovery engine.
SITE_SWEEPS = [
    'site:tipranks.com "Buy rating"', 'site:tipranks.com "Hold rating"', 'site:tipranks.com "Sell rating"',
    'site:tipranks.com "Remains a"', 'site:tipranks.com "Sticks to"', 'site:tipranks.com "price target"',
    'site:thefly.com "price target"', 'site:thefly.com upgraded OR downgraded OR initiated',
    'site:marketbeat.com "price target"', 'site:marketbeat.com upgraded OR downgraded',
    'site:benzinga.com "price target"', 'site:benzinga.com "maintains" OR "upgrades" OR "downgrades"',
    'site:streetinsider.com "price target"', 'site:investing.com "price target"', 'site:gurufocus.com "price target"',
    'site:seekingalpha.com analyst upgrade OR downgrade', 'site:investors.com analyst "price target"',
    'site:finance.yahoo.com analyst "price target"', 'site:barrons.com analyst upgrade OR downgrade',
]
HISTORY_SWEEPS = SITE_SWEEPS[:8] + ['"Remains a Buy on"', '"Sticks to Their Buy Rating"', '"Maintains Buy Rating"',
                                    '"Strong Buy" analyst', '"top pick" analyst', 'upgraded to "buy" analyst']

# Large, heavily covered US stocks: many analysts rate them, so they are searched on their own (plus the stocks that
# show up most in the collected ratings).
POPULAR = """AAPL MSFT NVDA AMZN GOOGL META TSLA AVGO AMD INTC QCOM TXN MU AMAT LRCX KLAC ADI MRVL NXPI ON MCHP ARM SMCI
DELL HPQ HPE NTAP WDC STX PSTG ANET CSCO IBM ORCL CRM ADBE NOW INTU SNOW PLTR PANW CRWD ZS FTNT NET DDOG MDB TEAM
WDAY SHOP UBER ABNB DASH NFLX DIS SPOT RBLX COIN HOOD SQ PYPL V MA AXP JPM BAC WFC C GS MS SCHW BLK
UNH LLY JNJ PFE MRK ABBV BMY AMGN GILD VRTX REGN ISRG TMO DHR ABT MDT SYK BSX CVS HUM CI
XOM CVX COP SLB OXY EOG BA LMT RTX NOC GE CAT DE HON MMM UPS FDX UNP
WMT COST TGT HD LOW NKE SBUX MCD CMG KO PEP PG CL MDLZ EL LULU
TSM ASML SONY BABA PDD JD NIO RIVN LCID F GM T VZ TMUS CMCSA CHTR""".split()


def _rx_rating(text: str) -> str | None:
    t = text.lower()
    for code, p in _STRONG + _WEAK:
        if re.fullmatch(rf"(?:{p})", t):
            return code
    return None


def grade_code(text: str | None) -> str | None:
    """Normalise any grade label ("Overweight", "Market Perform", "Strong-Buy") to SB/B/H/S/SS."""
    if not text:
        return None
    t = re.sub(r"\s+", " ", text.strip().lower().replace("_", " "))
    code = _rx_rating(t)
    if code:
        return code
    for c, p in _STRONG + _WEAK:
        if re.search(rf"\b(?:{p})\b", t):
            return c
    return None


def _num(s: str) -> float | None:
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return None


def firms_in(title: str) -> list[tuple[str, str, int]]:
    """[(canonical firm, alias text, position)] in order of appearance, distinct firms."""
    out, seen = [], set()
    for m in _FIRM_RX.finditer(title):
        canon = _ALIAS[m.group(1)]
        if canon not in seen:
            seen.add(canon)
            out.append((canon, m.group(1), m.start()))
    return out


def firm_names(info: dict) -> list[str]:
    f = info.get("firms") or []
    return list(f.keys()) if isinstance(f, dict) else list(f)


def firm_dates(info: dict, firm: str) -> tuple[str, str]:
    f = info.get("firms") or []
    if isinstance(f, dict):
        v = f.get(firm) or ["", ""]
        return (v[0] or "", v[1] or "") if isinstance(v, (list, tuple)) else ("", "")
    return "", ""


def firm_for(info: dict, mention: dict | None, d: str) -> str | None:
    """Which firm an analyst was at on date d: explicit dates > single firm > headline evidence > first listed."""
    names = firm_names(info)
    for f in names:
        since, until = firm_dates(info, f)
        if (since or until) and (not since or d >= since) and (not until or d <= until):
            return f
    if len(names) == 1:
        return names[0]
    spans = {f: v for f, v in ((mention or {}).get("firms") or {}).items() if not names or f in names}
    for f, (a, b) in spans.items():
        if a <= d <= b:
            return f
    if spans:
        def dist(f):
            a, b = spans[f]
            return min(abs((date.fromisoformat(d) - date.fromisoformat(x)).days) for x in (a, b))
        return min(spans, key=dist)
    return names[0] if names else None


def parse_pinned(items) -> dict[str, str | None]:
    """["Jane Doe", "John Roe (Wedbush)"] -> {"Jane Doe": None, "John Roe": "Wedbush"}"""
    out = {}
    for s in items or []:
        m = re.match(r"\s*(.+?)\s*(?:\((.+)\))?\s*$", str(s))
        if m and m.group(1):
            firm = m.group(2)
            fm = _FIRM_RX.search(firm or "")
            out[m.group(1)] = _ALIAS[fm.group(1)] if fm else (firm.strip() if firm else None)
    return out


class Matcher:
    """Turns a headline into (firm, ticker, rating, action, price target, analyst)."""

    def __init__(self, tmap: dict, names: dict, analysts: dict):
        self.tmap = tmap
        self.names = names
        first: dict[str, set] = {}
        for v in tmap.values():
            w = sec.norm_name(v["name"]).split()
            if len(w) >= 2 and len(w[0]) >= 4 and w[0] not in _STOP:
                first.setdefault(w[0], set()).add(v["cik"])
        self.first = {}
        for v in tmap.values():                         # unique first word, e.g. "dell" -> Dell Technologies
            w = sec.norm_name(v["name"]).split()
            if w and len(first.get(w[0], ())) == 1:
                self.first.setdefault(w[0], v)
        self.people = []                                # (canonical name, regex, last-name regex, firms)
        for name, info in analysts.items():
            variants = [name] + list(info.get("aka") or [])
            rx = re.compile(r"\b(?:" + "|".join(re.escape(v) for v in variants) + r")\b", re.I)
            last = name.split()[-1]
            last_rx = re.compile(rf"(?<![A-Za-z]){re.escape(last)}(?![A-Za-z])") if len(last) >= 4 else None
            self.people.append((name, rx, last_rx, set(firm_names(info))))

    # -- pieces ---------------------------------------------------------------------------------------------------
    def tickers(self, title: str) -> list[str]:
        out = []
        for m in _TICKER_RX.finditer(title):
            t = next(g for g in m.groups() if g)
            for cand in (t, t.replace(".", "-")):
                if cand in self.tmap and cand not in _NOT_TICKERS and cand not in out:
                    out.append(cand)
                    break
        return out

    def company(self, title: str, skip_spans: list[tuple[int, int]]) -> str | None:
        text = list(title)
        for a, b in skip_spans:
            text[a:b] = " " * (b - a)
        clean = _PT_RX.sub(" ", "".join(text))
        clean = re.sub(r"\([^)]*\)", " ", clean)
        words = re.findall(r"[A-Za-z0-9][A-Za-z0-9&.'’-]*", clean)
        for n in (4, 3, 2, 1):
            for i in range(len(words) - n + 1):
                chunk = words[i:i + n]
                if not chunk[0][0].isupper():
                    continue
                key = sec.norm_name(" ".join(chunk).replace("’s", "").replace("'s", ""))
                if not key or (n == 1 and (len(key) < 4 or key in _STOP)):
                    continue
                hit = self.names.get(key) or (self.first.get(key) if n == 1 else None)
                if hit:
                    return hit["ticker"]
        return None

    def person(self, title: str, firms: set[str]) -> str | None:
        for name, rx, last_rx, pfirms in self.people:
            if rx.search(title):
                return name
            if last_rx and pfirms & firms and last_rx.search(title):
                return name
        return None

    def other_person(self, title: str, firm_alias: str | None) -> str | None:
        """Analyst names that are not (yet) followed: 'analyst Jane Doe', "Citi's Jane Doe", 'Jane Doe of Citi',
        'Jane Doe Remains a Buy on ...' (TipRanks-style)."""
        nm = r"([A-Z][a-z]+(?: [A-Z]\.)? [A-Z][a-zA-Z’'-]{1,20})"
        pats = [rf"\b[Aa]nalyst {nm}", rf"^{nm} (?:{_LEAD_VERBS})\b"]
        if firm_alias:
            fa = re.escape(firm_alias)
            pats += [rf"{fa}(?:'s|’s) (?:[a-z]+ )?(?:analyst )?{nm}", rf"{nm},? (?:an analyst )?(?:of|at|from) {fa}"]
        for p in pats:
            m = re.search(p, title)
            if m:
                cand = m.group(1).strip()
                w = cand.lower().split()
                if w[0] in _STOP or w[-1] in _STOP or w[-1] in {"says", "sees", "said", "rating", "price"}:
                    continue
                if _FIRM_RX.search(cand):
                    continue
                key = sec.norm_name(cand)
                if key in self.names or (key.split() and key.split()[0] in self.first):   # a company, not a person
                    continue
                return cand
        return None

    @staticmethod
    def rating(title: str, action: str | None) -> tuple[str | None, str | None]:
        """(new rating, previous rating) from a headline."""
        if action in ("up", "down"):
            to = re.search(rf"\bto (?:an? |a ['‘\"]?|the )?({_RATING_ALL})\b", title, re.I)
            fr = re.search(rf"\bfrom (?:an? )?({_RATING_ALL})\b", title, re.I)
            if to:
                return grade_code(to.group(1)), grade_code(fr.group(1)) if fr else None
        hits = []
        for m in re.finditer(rf"\b({_RATING_ANY})\b", title, re.I):
            if re.search(r"\bfrom (?:an? )?$", title[:m.start()], re.I):
                continue
            hits.append(grade_code(m.group(1)))
        for m in re.finditer(rf"\b(?:to|at|a|an|as) ['‘\"]?({_RATING_ALL})['’\"]?(?= rating|\b)", title, re.I):
            hits.append(grade_code(m.group(1)))
        for m in re.finditer(rf"\b({_RATING_ALL})[- ]rat(?:ing|ed)\b", title, re.I):
            hits.append(grade_code(m.group(1)))
        codes = {h for h in hits if h}
        if codes == {"SB", "B"}:            # "top pick ... Buy rating": the stronger call wins
            codes = {"SB"}
        if codes == {"SS", "S"}:
            codes = {"SS"}
        if len(codes) == 1:
            return codes.pop(), None
        to = re.search(rf"\bto (?:an? )?({_RATING_ALL})\b", title, re.I)
        return (grade_code(to.group(1)), None) if to else (None, None)

    @staticmethod
    def action(title: str) -> str | None:
        for act, p in _ACTIONS:
            if re.search(p, title, re.I):
                return act
        return None

    @staticmethod
    def targets(title: str) -> tuple[float | None, float | None, str | None]:
        """(new price target, previous target, 'pt_up'/'pt_down'/None)."""
        if not _PT_RX.search(title):
            return None, None, None
        to = re.search(r"\bto \$\s?(\d[\d,]*(?:\.\d+)?)", title)
        fr = re.search(r"\bfrom \$\s?(\d[\d,]*(?:\.\d+)?)", title)
        anyv = re.findall(r"\$\s?(\d[\d,]*(?:\.\d+)?)(?!\d|\s?(?:billion|million|bn|mln|trillion|[BMK]\b))", title)
        pt = _num(to.group(1)) if to else (_num(anyv[0]) if len(anyv) == 1 else None)
        ppt = _num(fr.group(1)) if fr else None
        direction = None
        if re.search(r"\b(rais|lift|boost|hik|increas|bump)\w*|\bups\b", title, re.I):
            direction = "pt_up"
        elif re.search(r"\b(lower|cut|trim|reduc|slash)\w*", title, re.I):
            direction = "pt_down"
        if pt and ppt and not direction:
            direction = "pt_up" if pt > ppt else "pt_down" if pt < ppt else None
        return pt, ppt, direction

    # -- whole headline -------------------------------------------------------------------------------------------
    def parse(self, title: str) -> dict:
        """Returns {'mention': {...} or None, 'rating': {...} or None}. rating['f'] is None when only the analyst
        is named (the caller fills in their firm)."""
        t = title.strip()
        fs = firms_in(t)
        spans = [(m.start(), m.end()) for m in _FIRM_RX.finditer(t)]
        for _, rx, _, _ in self.people:
            spans += [(m.start(), m.end()) for m in rx.finditer(t)]
        tick = self.tickers(t)
        if not tick:
            c = self.company(t, spans)
            tick = [c] if c else []
        if tick:                                                 # the firm is the subject, not the rater
            fs = [f for f in fs if FIRM_TICKERS.get(f[0]) not in tick]
        firms = {f for f, _, _ in fs}
        who = self.person(t, firms)
        new_name = None if who else self.other_person(t, fs[0][1] if len(fs) == 1 else None)
        name = who or new_name
        out = {"mention": None, "rating": None}
        if name and tick:
            out["mention"] = {"a": name, "followed": bool(who), "t": tick[0], "f": fs[0][0] if len(fs) == 1 else None}
        if not tick or len(tick) > 1 or t.endswith("?") or len(fs) > 1 or (not fs and not name):
            return out
        act = self.action(t)
        r, prev = self.rating(t, act)
        pt, ppt, ptdir = self.targets(t)
        if not r and not pt and act not in ("up", "down", "init") and not (ptdir and name):
            return out
        if not fs and not r and not pt:                          # name-only headline needs a rating or target
            return out
        if r and act is None:
            act = "main"
        if act in (None, "main") and ptdir:
            act = ptdir
        out["rating"] = {"t": tick[0], "f": fs[0][0] if fs else None, "a": name, "r": r, "pr": prev,
                         "act": act or "main", "pt": pt, "ppt": ppt}
        return out


# ---------------------------------------------------------------------------------------------------------------------
# State

class Store:
    """state/analysts.json: ratings + mentions + finished backfill windows + API bookkeeping."""

    def __init__(self, path: Path):
        self.path = path
        s = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        self.ratings: list[dict] = s.get("ratings", [])
        self.mentions: dict = s.get("mentions", {})   # analyst -> {"firms": {firm: [first, last]}, "tickers": {t: last}}
        self.done: dict = s.get("done", {})           # finished historical query windows
        self.api: dict = s.get("api", {})             # per-source bookkeeping (daily counters, last fetch per ticker)
        self.meta: dict = s.get("meta", {})
        self._idx: dict[tuple, list[int]] = {}
        for i, r in enumerate(self.ratings):
            self._idx.setdefault(self._key(r), []).append(i)
        self.added: list[dict] = []

    @staticmethod
    def _key(r: dict) -> tuple:
        return (r["t"], r["f"], r.get("r") or "", r.get("pt") or 0)

    def add(self, r: dict) -> bool:
        """Insert unless the same firm/ticker/rating/target was already logged within 4 days (same call, many outlets)."""
        if not (r.get("t") and r.get("f") and r.get("d")):
            return False
        d = date.fromisoformat(r["d"])
        for i in self._idx.get(self._key(r), []):
            old = self.ratings[i]
            if abs((date.fromisoformat(old["d"]) - d).days) <= 4:
                for k in ("a", "pr", "ppt", "u", "h"):
                    if r.get(k) and not old.get(k):
                        old[k] = r[k]
                if r.get("act") in ("up", "down", "init") and old.get("act") not in ("up", "down", "init"):
                    old["act"] = r["act"]
                if r["src"] not in old["src"]:
                    old["src"] = (old["src"] + "," + r["src"])[:60]
                return False
        r = {k: v for k, v in r.items() if v not in (None, "")}
        self._idx.setdefault(self._key(r), []).append(len(self.ratings))
        self.ratings.append(r)
        self.added.append(r)
        return True

    def mention(self, analyst: str, firm: str | None, ticker: str | None, d: str):
        m = self.mentions.setdefault(analyst, {"firms": {}, "tickers": {}, "n": 0})
        m["n"] = m.get("n", 0) + 1
        if firm:
            span = m["firms"].setdefault(firm, [d, d])
            span[0], span[1] = min(span[0], d), max(span[1], d)
        if ticker:
            m["tickers"][ticker] = max(m["tickers"].get(ticker, ""), d)

    def save(self):
        self.ratings.sort(key=lambda r: r["d"])
        self.ratings = self.ratings[-120000:]
        old = (date.today() - timedelta(days=400)).isoformat()
        for r in self.ratings:
            if r["d"] < old:
                r.pop("h", None)                       # the link stays; headline text only for the last ~13 months
        if len(self.mentions) > 3000:                  # keep the most-mentioned names
            keep = sorted(self.mentions, key=lambda a: -self.mentions[a].get("n", 0))[:3000]
            self.mentions = {a: self.mentions[a] for a in keep}
        data = {"ratings": self.ratings, "mentions": self.mentions, "done": self.done, "api": self.api,
                "meta": self.meta}
        self.path.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------------------------------------------------------------
# Who: followed (config) + pinned + auto-followed (often seen) + discovered (shown only)

def people_sets(cfg: dict, store: Store) -> tuple[dict, dict]:
    """(collect, display). collect = analysts we actively search for; display = collect + discovered names."""
    collect = {n: {**i, "followed": True} for n, i in (cfg.get("analysts") or DEFAULT_ANALYSTS).items()}
    lower = {n.lower(): n for n in collect}
    for owner, info in list(collect.items()):
        for aka in info.get("aka") or []:
            lower[aka.lower()] = owner
    for name, firm in parse_pinned(cfg.get("analysts_pinned")).items():
        canon = lower.get(name.lower())
        if canon:
            collect[canon]["pin"] = True
            if firm and firm not in firm_names(collect[canon]) and not isinstance(collect[canon].get("firms"), dict):
                collect[canon]["firms"] = firm_names(collect[canon]) + [firm]
        else:
            collect[name] = {"firms": [firm] if firm else [], "followed": True, "pin": True, "sector": ""}
            lower[name.lower()] = name
    counts: dict[str, dict] = {}
    for r in store.ratings:
        a = r.get("a")
        if a and a not in collect:
            c = counts.setdefault(a, {"n": 0, "firms": {}})
            c["n"] += 1
            c["firms"][r["f"]] = c["firms"].get(r["f"], 0) + 1
    display = dict(collect)
    auto = 0
    perf = (store.meta.get("perf") or {})       # score per analyst from the previous run (best ones searched first)
    for a in sorted(counts, key=lambda a: (-(perf.get(a) or 0), -counts[a]["n"])):
        c = counts[a]
        firms = sorted(c["firms"], key=lambda f: -c["firms"][f])
        if c["n"] >= cfg["analyst_auto_follow_min"] and auto < cfg["analyst_auto_follow_max"]:
            collect[a] = {"firms": firms[:2], "followed": False, "auto": True, "sector": ""}
            display[a] = collect[a]
            auto += 1
        elif c["n"] >= cfg["analyst_discover_min"]:
            display[a] = {"firms": firms[:2], "followed": False, "sector": ""}
    return collect, display


# ---------------------------------------------------------------------------------------------------------------------
# Collectors

def _months_back(today: date, years: int) -> list[tuple[str, str]]:
    """Finished calendar months, newest first: [(after, before)]."""
    out = []
    y, m = today.year, today.month
    for _ in range(years * 12):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        start = date(y, m, 1)
        end = date(y + (m == 12), m % 12 + 1, 1)
        out.append((start.isoformat(), end.isoformat()))
    return out


def _quarters_back(today: date, years: int) -> list[tuple[str, str]]:
    months = _months_back(today, years)
    out = []
    for i in range(0, len(months), 3):
        chunk = months[i:i + 3]
        out.append((chunk[-1][0], chunk[0][1]))
    return out


def _short(firm: str) -> str:
    return FIRMS.get(firm, [firm])[-1]


class Collector:
    def __init__(self, cfg: dict, store: Store, matcher: Matcher, people: dict, today: date, log):
        self.cfg, self.store, self.m, self.people, self.today, self.log = cfg, store, matcher, people, today, log
        self.t0 = time.monotonic()
        self.news_calls = 0          # all searches (incl. cached)
        self.net_calls = 0           # real Google News requests
        self.news_fail = 0
        self.counts = {"news": 0, "fmp": 0, "finnhub": 0, "manual": 0}

    def time_left(self) -> bool:
        return time.monotonic() - self.t0 < self.cfg["analyst_seconds"]

    def firm_of(self, analyst: str, d: str) -> str | None:
        return firm_for(self.people.get(analyst, {}), self.store.mentions.get(analyst), d)

    def ingest(self, items: list[dict], src: str):
        for it in items:
            title = re.sub(r"\s+-\s+[^-]{2,60}$", "", it["title"]) if it.get("source") else it["title"]
            d = it.get("date") or self.today.isoformat()
            p = self.m.parse(title)
            men = p["mention"]
            if men:
                self.store.mention(men["a"], men["f"] or self.firm_of(men["a"], d), men["t"], d)
            r = p["rating"]
            if r:
                if not r["f"]:
                    r["f"] = self.firm_of(r["a"], d) if r.get("a") else None
                    if not r["f"]:
                        continue
                rec = {**r, "d": d, "src": src, "u": it.get("url", ""), "h": title[:160]}
                if self.store.add(rec):
                    self.counts[src] += 1

    def _news(self, q: str, window: str | None, ttl: float) -> list[dict] | None:
        """None = stop (budget, time or Google refusing); [] = nothing found."""
        if self.news_fail >= 2 or not self.time_left():
            return None
        if not news.is_cached(q, window, ttl):
            if self.net_calls >= self.cfg["analyst_news_per_run"]:
                return None
            self.net_calls += 1
        self.news_calls += 1
        try:
            return news.rss(q, window, 100, ttl)
        except Exception as ex:
            self.news_fail += 1
            self.log(f"Analisten: Google News '{q[:60]}' faalde ({ex})")
            return [] if self.news_fail < 2 else None

    def _run(self, queries: list[tuple[str, str | None, float]]) -> bool:
        for q, window, ttl in queries:
            items = self._news(q, window, ttl)
            if items is None:
                return False
            self.ingest(items, "news")
        return True

    def _firms(self, name: str, info: dict) -> list[str]:
        return firm_names(info) or list((self.store.mentions.get(name) or {}).get("firms", {}))[:2]

    # -- Google News ----------------------------------------------------------------------------------------------
    def news_people(self):
        qs = []
        for name, info in sorted(self.people.items(), key=lambda kv: (not kv[1].get("pin"), not kv[1]["followed"])):
            for firm in self._firms(name, info):
                qs.append((f'"{name}" "{_short(firm)}"', "30d", 12))
            qs.append((f'"{name}" rating OR "price target" OR upgrade OR downgrade', "30d", 12))
        return self._run(qs)

    def news_top(self):
        """The best analysts (score from the previous run) + pinned: every run, last 2 days, so new calls arrive fast."""
        perf = self.store.meta.get("perf") or {}
        top = [a for a in sorted(perf, key=lambda a: -perf[a])][:self.cfg["analyst_top_fast"]]
        top = list(dict.fromkeys([a for a, i in self.people.items() if i.get("pin")] + top))
        return self._run([(f'"{a}"', "2d", 1.5) for a in top])

    def news_market(self):
        return self._run([(q, "2d", 1.5) for q in MARKET_SWEEPS])

    def news_sites(self):
        return self._run([(q, "2d", 1.5) for q in SITE_SWEEPS])

    def stocks(self) -> list[str]:
        """Popular stocks + the stocks that appear most in the collected ratings."""
        cnt: dict[str, int] = {}
        for r in self.store.ratings[-30000:]:
            cnt[r["t"]] = cnt.get(r["t"], 0) + 1
        top = sorted(cnt, key=lambda t: -cnt[t])[:250]
        out = list(dict.fromkeys(POPULAR + top))
        return [t for t in out if t in self.m.tmap]

    def news_stocks_recent(self):
        st = self.stocks()
        if not st:
            return True
        start = self.store.meta.get("stock_cursor", 0) % len(st)
        for i in range(min(len(st), self.cfg["analyst_stock_queries_per_run"])):
            t = st[(start + i) % len(st)]
            items = self._news(f'{t} analyst "price target" OR upgrade OR downgrade OR rating', "7d", 24)
            if items is None:
                return False
            self.ingest(items, "news")
            self.store.meta["stock_cursor"] = (start + i + 1) % len(st)
        return True

    def news_firms(self, followed_only: bool):
        mine = sorted({f for n, i in self.people.items() for f in self._firms(n, i) if f in FIRMS})
        firms = mine if followed_only else [f for f in FIRMS if f not in mine]
        qs = []
        for f in firms:
            a = _short(f)
            qs.append((f'"{a}" "price target"', "3d", 8))
            qs.append((f'"{a}" upgrades OR downgrades OR initiates OR reiterates OR maintains', "3d", 8))
        return self._run(qs)

    def pairs(self) -> list[tuple[str, str]]:
        """(firm, ticker) pairs that searched-for analysts cover; pinned and followed first."""
        out: dict[tuple[str, str], int] = {}
        named: dict[str, set] = {}
        for r in self.store.ratings:
            if r.get("a"):
                named.setdefault(r["a"], set()).add(r["t"])
        for name, info in self.people.items():
            cov = set(info.get("tickers") or []) | set((self.store.mentions.get(name) or {}).get("tickers", {}))
            cov |= named.get(name, set())
            prio = 0 if info.get("pin") else 1 if info["followed"] else 2
            for t in cov:
                for f in self._firms(name, info):
                    out[(f, t)] = min(out.get((f, t), 9), prio)
        return sorted(out, key=lambda k: (out[k], k))

    def news_pairs_recent(self):
        pairs = self.pairs()
        if not pairs:
            return True
        start = self.store.meta.get("pair_cursor", 0) % len(pairs)
        for i in range(min(len(pairs), self.cfg["analyst_pair_queries_per_run"])):
            f, t = pairs[(start + i) % len(pairs)]
            items = self._news(f'"{_short(f)}" {t} rating OR "price target" OR upgrade OR downgrade', "30d", 24)
            if items is None:
                return False
            self.ingest(items, "news")
            self.store.meta["pair_cursor"] = (start + i + 1) % len(pairs)
        return True

    def news_backfill(self):
        years = self.cfg["analyst_backfill_years"]
        jobs = []
        for name, info in self.people.items():
            prio = 0 if info.get("pin") or info["followed"] else 1
            for a, b in _months_back(self.today, years):
                jobs.append((a, prio, f'"{name}" rating OR "price target" OR upgrade OR downgrade after:{a} before:{b}'))
        for f, t in self.pairs():
            for a, b in _quarters_back(self.today, years):
                jobs.append((a, 1, f'"{_short(f)}" {t} rating OR "price target" OR upgrade OR downgrade after:{a} before:{b}'))
        for a, b in _months_back(self.today, years):                    # discovery: who rated what, back in time
            for q in HISTORY_SWEEPS:
                jobs.append((a, 2, f'{q} after:{a} before:{b}'))
        for t in POPULAR[:80]:
            if t in self.m.tmap:
                for a, b in _quarters_back(self.today, years):
                    jobs.append((a, 3, f'{t} analyst "price target" OR upgrade OR downgrade after:{a} before:{b}'))
        jobs.sort(key=lambda j: (-int(j[0].replace("-", "")), j[1]))      # newest history first, for everyone
        todo = [q for _, _, q in jobs if q not in self.store.done]
        self.store.meta["backfill_total"] = len(jobs)
        self.store.meta["backfill_left"] = len(todo)
        for q in todo[:self.cfg["analyst_backfill_per_run"]]:
            items = self._news(q, None, 24 * 30)
            if items is None:
                break
            self.ingest(items, "news")
            self.store.done[q] = self.today.isoformat()
            self.store.meta["backfill_left"] -= 1

    # -- APIs with a free key -------------------------------------------------------------------------------------
    def _api_ok(self, src: str, ticker: str, days: int = 7) -> bool:
        day = self.today.isoformat()
        cnt = self.store.api.setdefault("count", {})
        if cnt.get("day") != day:
            cnt.clear()
            cnt["day"] = day
        last = self.store.api.setdefault("last", {}).get(f"{src}:{ticker}")
        if days and last and (self.today - date.fromisoformat(last)).days < days:
            return False
        return cnt.get(src, 0) < self.cfg["analyst_api_per_day"] and self.time_left()

    def _api_used(self, src: str, ticker: str, calls: int = 1):
        cnt = self.store.api["count"]
        cnt[src] = cnt.get(src, 0) + calls
        self.store.api["last"][f"{src}:{ticker}"] = self.today.isoformat()

    def _fmp_target_rows(self, rows, default_t: str | None = None):
        for x in rows if isinstance(rows, list) else []:
            t = (x.get("symbol") or default_t or "").upper()
            d = (x.get("publishedDate") or "")[:10]
            firm = self._canon_firm(x.get("analystCompany") or "")
            name = (x.get("analystName") or "").strip() or None
            head = x.get("newsTitle") or ""
            p = self.m.parse(head)["rating"] or {}
            pt = x.get("priceTarget") or x.get("adjPriceTarget")
            if name:
                name = self._canon_person(name)
                self.store.mention(name, firm, t, d or self.today.isoformat())
            if d and firm and t:
                if self.store.add({"d": d, "t": t, "f": firm, "a": name, "r": p.get("r"), "pr": p.get("pr"),
                                   "act": p.get("act") or "pt", "pt": pt, "ppt": p.get("ppt"), "src": "fmp",
                                   "u": x.get("newsURL") or "", "h": head[:160]}):
                    self.counts["fmp"] += 1

    def _fmp_grade_rows(self, rows, default_t: str | None = None):
        for x in rows if isinstance(rows, list) else []:
            t = (x.get("symbol") or default_t or "").upper()
            firm = self._canon_firm(x.get("gradingCompany") or "")
            d = (x.get("date") or x.get("publishedDate") or "")[:10]
            if firm and t and d:
                act = {"upgrade": "up", "downgrade": "down", "initialise": "init", "init": "init",
                       "initiate": "init"}.get((x.get("action") or "").lower(), "main")
                if self.store.add({"d": d, "t": t, "f": firm, "r": grade_code(x.get("newGrade")),
                                   "pr": grade_code(x.get("previousGrade")), "act": act, "src": "fmp",
                                   "u": x.get("newsURL") or "", "h": (x.get("newsTitle") or "")[:160]}):
                    self.counts["fmp"] += 1

    def fmp(self, tickers: list[str]):
        key = os.environ.get("FMP_API_KEY", "").strip()
        if not key:
            return
        base = "https://financialmodelingprep.com/stable/"
        if self._api_ok("fmp", "_latest", 0):           # market-wide feeds, every run (3 pages each)
            for path, fn in (("price-target-latest-news", self._fmp_target_rows),
                             ("grades-latest-news", self._fmp_grade_rows)):
                for page in range(3):
                    try:
                        fn(net.get_json(base + path + "?" + urllib.parse.urlencode({"page": page, "limit": 100,
                                                                                    "apikey": key})))
                    except Exception as ex:
                        self.log(f"Analisten: FMP {path} niet beschikbaar ({str(ex)[:60]})")
                        break
            self._api_used("fmp", "_latest", 6)
        for t in tickers:
            if not self._api_ok("fmp", t):
                continue
            try:
                q = urllib.parse.urlencode({"symbol": t, "page": 0, "limit": 100, "apikey": key})
                self._fmp_target_rows(net.get_json(base + "price-target-news?" + q), t)
                q = urllib.parse.urlencode({"symbol": t, "apikey": key})
                self._fmp_grade_rows(net.get_json(base + "grades?" + q), t)
                self._api_used("fmp", t, 2)
            except Exception as ex:
                self.log(f"Analisten: FMP {t} faalde ({str(ex)[:80]}); FMP overgeslagen deze run")
                return

    def finnhub(self, tickers: list[str]):
        key = os.environ.get("FINNHUB_API_KEY", "").strip()
        if not key:
            return
        for t in tickers:
            if not self._api_ok("finnhub", t):
                continue
            try:
                rows = net.get_json("https://finnhub.io/api/v1/stock/upgrade-downgrade?" +
                                    urllib.parse.urlencode({"symbol": t, "token": key}))
                for x in rows if isinstance(rows, list) else []:
                    firm = self._canon_firm(x.get("company") or "")
                    if not firm or not x.get("gradeTime"):
                        continue
                    d = datetime.fromtimestamp(int(x["gradeTime"]), timezone.utc).date().isoformat()
                    act = {"up": "up", "down": "down", "init": "init"}.get(x.get("action"), "main")
                    if self.store.add({"d": d, "t": t, "f": firm, "r": grade_code(x.get("toGrade")),
                                       "pr": grade_code(x.get("fromGrade")), "act": act, "src": "finnhub"}):
                        self.counts["finnhub"] += 1
                self._api_used("finnhub", t)
                time.sleep(1.1)                       # free plan: 60 calls/minute
            except Exception as ex:
                self.log(f"Analisten: Finnhub {t} faalde ({str(ex)[:80]}); Finnhub overgeslagen deze run")
                return

    def csv_import(self, path: Path):
        if not path.exists():
            return
        lines = [ln for ln in path.read_text(encoding="utf-8-sig").splitlines() if ln.strip() and not ln.startswith("#")]
        for row in csv.DictReader(lines):
            try:
                d = date.fromisoformat((row.get("date") or "").strip()[:10]).isoformat()
            except ValueError:
                continue
            t = (row.get("ticker") or "").strip().upper()
            name = (row.get("analyst") or "").strip()
            name = self._canon_person(name) if name else None
            firm = self._canon_firm(row.get("firm") or "") or (self.firm_of(name, d) if name else None)
            pt = _num((row.get("price_target") or "").replace("$", "").strip() or "x")
            act = (row.get("action") or "").strip().lower()
            act = {"upgrade": "up", "downgrade": "down", "initiate": "init", "init": "init", "up": "up",
                   "down": "down"}.get(act, "main")
            rec = {"d": d, "t": t, "f": firm, "a": name, "r": grade_code(row.get("rating")), "act": act, "pt": pt,
                   "src": "manual", "u": (row.get("url") or "").strip()}
            if name and firm:
                self.store.mention(name, firm, t, d)
            if self.store.add(rec):
                self.counts["manual"] += 1

    def _canon_firm(self, s: str) -> str | None:
        s = s.strip()
        if not s:
            return None
        m = _FIRM_RX.search(s)
        return _ALIAS[m.group(1)] if m else s

    def _canon_person(self, s: str) -> str:
        s = re.sub(r"\s+", " ", s).strip()
        for name, info in self.people.items():
            if s.lower() in [v.lower() for v in [name] + list(info.get("aka") or [])]:
                return name
        return s


# ---------------------------------------------------------------------------------------------------------------------
# Attribution + performance

def attribute(store: Store, people: dict) -> list[tuple[dict, str, str]]:
    """[(rating, analyst, 'name'|'firm')] for every rating we can tie to a known analyst."""
    cover: dict[str, dict[str, int]] = {}
    spans: dict[str, dict[str, list[str]]] = {}
    for a in people:
        cover[a] = {t: 3 for t in people[a].get("tickers") or []}
        m = store.mentions.get(a) or {}
        for t in m.get("tickers", {}):
            cover[a][t] = cover[a].get(t, 0) + 2
        spans[a] = {f: list(v) for f, v in (m.get("firms") or {}).items()}
    for r in store.ratings:
        a = r.get("a")
        if a in people:
            cover[a][r["t"]] = cover[a].get(r["t"], 0) + 1
            s = spans[a].setdefault(r["f"], [r["d"], r["d"]])
            s[0], s[1] = min(s[0], r["d"]), max(s[1], r["d"])
    by_firm: dict[str, list[str]] = {}
    for a, info in people.items():
        for f in set(firm_names(info)) | set(spans[a]):
            by_firm.setdefault(f, []).append(a)

    def in_tenure(a: str, f: str, d: str) -> bool:
        since, until = firm_dates(people[a], f)
        if since or until:
            return (not since or d >= since) and (not until or d <= until)
        firms = {g: v for g, v in spans[a].items() if g in set(firm_names(people[a])) | {f}}
        if len(firms) <= 1 or f not in firms:
            return True                                  # one known firm: assume the whole history is there
        first, last = firms[f]
        earliest = min(v[0] for v in firms.values())
        latest = max(v[1] for v in firms.values())
        lo = "" if first == earliest else (date.fromisoformat(first) - timedelta(days=180)).isoformat()
        hi = "9999" if last == latest else (date.fromisoformat(last) + timedelta(days=180)).isoformat()
        return lo <= d <= hi

    out = []
    for r in store.ratings:
        a = r.get("a")
        if a in people:
            out.append((r, a, "name"))
            continue
        if a:
            continue
        cands = [x for x in by_firm.get(r["f"], []) if cover[x].get(r["t"]) and in_tenure(x, r["f"], r["d"])]
        if len(cands) > 1:
            cands.sort(key=lambda x: -cover[x][r["t"]])
            if cover[cands[0]][r["t"]] == cover[cands[1]][r["t"]]:
                continue
        if cands:
            out.append((r, cands[0], "firm"))
    return out


def _at(h: dict, iso: str) -> tuple[str, float] | None:
    i = bisect.bisect_left(h["d"], iso)
    if i >= len(h["d"]):
        return None
    return h["d"][i], h["c"][i]


def split_factor(h: dict | None, since: str) -> float:
    """Product of split ratios after `since` (a $600 target before a 10:1 split = $60 today)."""
    f = 1.0
    for d, ratio in (h or {}).get("s") or []:
        if d > since and ratio:
            f *= ratio
    return f


def effective_ratings(ratings: list[dict]) -> dict[int, str]:
    """id(rating) -> rating code; price-target-only notes inherit the firm's last rating on that ticker."""
    last: dict[tuple, str] = {}
    out = {}
    for r in sorted(ratings, key=lambda x: x["d"]):
        k = (r["f"], r["t"])
        if r.get("r"):
            last[k] = r["r"]
        if k in last:
            out[id(r)] = last[k]
    return out


def measure(r: dict, code: str | None, hist: dict | None, bench: dict | None, today: date) -> dict:
    """Return since the rating (max 12 months), in the rating's direction, vs SPY; plus the price-target check."""
    if not hist:
        return {}
    p0 = _at(hist, r["d"])
    if not p0:
        return {}
    end = (date.fromisoformat(r["d"]) + timedelta(days=365)).isoformat()
    p1 = _at(hist, end) or (hist["d"][-1], hist["c"][-1])
    ret = p1[1] / p0[1] - 1
    age = (today - date.fromisoformat(r["d"])).days
    out = {"p0": p0[1], "ret": round(ret, 4), "age": age, "done": age >= 365}
    b0 = _at(bench, r["d"]) if bench else None
    if b0:
        b1 = _at(bench, end) or (bench["d"][-1], bench["c"][-1])
        out["x"] = round(ret - (b1[1] / b0[1] - 1), 4)
    sign = DIRECTION.get(code or "", 0)
    if sign:
        out["sret"] = round(sign * ret, 4)
        if "x" in out:
            out["sx"] = round(sign * out["x"], 4)
    if r.get("pt"):
        pta = r["pt"] / split_factor(hist, r["d"])
        if 0.2 <= pta / p0[1] <= 5:                      # otherwise a parsing error or wrong currency
            out["pta"] = round(pta, 2)
            out["up0"] = round(pta / p0[1] - 1, 4)
            i0 = bisect.bisect_left(hist["d"], r["d"])
            i1 = bisect.bisect_right(hist["d"], end)
            up = pta >= p0[1]
            j = next((k for k in range(i0, i1) if (hist["c"][k] >= pta if up else hist["c"][k] <= pta)), None)
            if j is not None:
                out["pth"] = True
                out["ptd"] = (date.fromisoformat(hist["d"][j]) - date.fromisoformat(r["d"])).days
            elif age >= 365:
                out["pth"] = False
            if age >= 365:
                out["pte"] = round(p1[1] / pta - 1, 4)
    return out


def stats(rows: list[dict], min_n: int) -> dict:
    """Leaderboard numbers. A rating counts once it is 30+ days old; repeats of the same call within 30 days on the
    same stock count once (otherwise every price-target tweak would be a new 'win')."""
    counted, last = [], {}
    for r in sorted(rows, key=lambda x: x["d"]):
        if r.get("sret") is None or r.get("age", 0) < 30:
            continue
        prev = last.get(r["t"])
        if prev and prev["code"] == r["code"] and (date.fromisoformat(r["d"]) - date.fromisoformat(prev["d"])).days < 30:
            continue
        last[r["t"]] = r
        counted.append(r)
    n = len(counted)
    hits = sum(1 for r in counted if r["sret"] > 0)
    xs = [r["sx"] for r in counted if r.get("sx") is not None]
    avg = sum(r["sret"] for r in counted) / n if n else None
    avgx = sum(xs) / len(xs) if xs else None
    # 0-100: 60% success rate (shrunk towards 50% for small samples) + 40% average excess return vs SPY
    score = round(100 * (0.6 * (hits + 2.5) / (n + 5) + 0.4 * min(1.0, max(0.0, 0.5 + (avgx or 0))))) if n else None
    strong = [r for r in counted if r["code"] in STRONG]
    pts = [r for r in rows if r.get("pth") is not None and r.get("age", 0) >= 30]
    days = sorted(r["ptd"] for r in pts if r.get("ptd") is not None)
    ups = [r["up0"] for r in rows if r.get("up0") is not None]
    errs = [abs(r["pte"]) for r in rows if r.get("pte") is not None]
    mix: dict[str, int] = {}
    for r in rows:
        mix[r["code"]] = mix.get(r["code"], 0) + 1
    return {"n": n, "hits": hits, "hr": hits / n if n else None, "beat": sum(1 for x in xs if x > 0) / len(xs) if xs else None,
            "avg": avg, "avgx": avgx, "score": score if n >= min_n else None, "mix": mix,
            "sn": len(strong), "shr": sum(1 for r in strong if r["sret"] > 0) / len(strong) if strong else None,
            "savg": sum(r["sret"] for r in strong) / len(strong) if strong else None,
            "ptn": len(pts), "pthr": sum(1 for r in pts if r["pth"]) / len(pts) if pts else None,
            "ptdays": days[len(days) // 2] if days else None,
            "ptup": sum(ups) / len(ups) if ups else None, "pterr": sum(errs) / len(errs) if errs else None}


def _close_on(h: dict, iso: str) -> float | None:
    """Last close on or before `iso`."""
    i = bisect.bisect_right(h["d"], iso) - 1
    return h["c"][i] if i >= 0 else None


def portfolio(rows: list[dict], hist: dict, bench: dict | None, today: date, max_pts: int = 120) -> dict | None:
    """Follow-the-signals portfolio: every week, equal weight in each stock the analyst currently has a call on
    (Buy/Strong Buy = long, Sell/Strong Sell = short, Hold = nothing; a call expires after 12 months).
    No positions = cash. Compared with buying the S&P 500 on the same first day."""
    if not bench or not bench.get("d"):
        return None
    calls: dict[str, list[tuple[str, int]]] = {}
    for r in sorted(rows, key=lambda x: x["d"]):
        if r.get("code") and r["t"] in hist:
            calls.setdefault(r["t"], []).append((r["d"], DIRECTION.get(r["code"], 0)))
    if not calls:
        return None
    first = min(c[0][0] for c in calls.values())
    i0 = bisect.bisect_left(bench["d"], first)
    grid = bench["d"][i0::5]
    if bench["d"] and (not grid or grid[-1] != bench["d"][-1]):
        grid.append(bench["d"][-1])
    if len(grid) < 6:
        return None
    px = {t: [_close_on(hist[t], g) for g in grid] for t in calls}
    cdates = {t: [d for d, _ in cl] for t, cl in calls.items()}
    v, b, vs, bs, exposure = 1.0, 1.0, [1.0], [1.0], []
    b0 = _close_on(bench, grid[0])
    for k in range(1, len(grid)):
        prev = grid[k - 1]
        rets = []
        for t, cl in calls.items():
            j = bisect.bisect_right(cdates[t], prev) - 1
            if j < 0:
                continue
            d, sign = cl[j]
            if not sign or (date.fromisoformat(prev) - date.fromisoformat(d)).days > 365:
                continue
            p0, p1 = px[t][k - 1], px[t][k]
            if p0 and p1:
                rets.append(sign * (p1 / p0 - 1))
        exposure.append(len(rets))
        if rets:
            v *= 1 + max(-0.9, sum(rets) / len(rets))
        vs.append(v)
        bc = _close_on(bench, grid[k])
        b = bc / b0 if bc and b0 else b
        bs.append(b)
    years = max(1 / 52, (date.fromisoformat(grid[-1]) - date.fromisoformat(grid[0])).days / 365.25)
    ann = v ** (1 / years) - 1 if v > 0 else -1.0
    bann = b ** (1 / years) - 1 if b > 0 else -1.0
    step = max(1, len(grid) // max_pts)
    idx = list(range(0, len(grid), step))
    if idx[-1] != len(grid) - 1:
        idx.append(len(grid) - 1)
    d0 = date.fromisoformat(grid[0])
    return {"tot": round(v - 1, 4), "btot": round(b - 1, 4), "ann": round(ann, 4), "bann": round(bann, 4),
            "annx": round(ann - bann, 4), "yrs": round(years, 2), "pos": exposure[-1] if exposure else 0,
            "d0": grid[0], "o": [(date.fromisoformat(grid[i]) - d0).days for i in idx],
            "v": [round(vs[i], 4) for i in idx], "b": [round(bs[i], 4) for i in idx]}


# ---------------------------------------------------------------------------------------------------------------------

def _weekly(h: dict, since: str) -> dict:
    i = bisect.bisect_left(h["d"], since)
    d0 = date.fromisoformat(h["d"][i]) if i < len(h["d"]) else None
    if not d0:
        return {}
    o, c = [], []
    for j in range(i, len(h["d"]), 5):
        o.append((date.fromisoformat(h["d"][j]) - d0).days)
        c.append(h["c"][j])
    if o and h["d"][-1] != h["d"][i + 5 * (len(o) - 1)]:
        o.append((date.fromisoformat(h["d"][-1]) - d0).days)
        c.append(h["c"][-1])
    return {"d0": d0.isoformat(), "o": o, "c": c}


def load_followed(cfg: dict) -> dict:
    a = cfg.get("analysts")
    return a if isinstance(a, dict) and a else DEFAULT_ANALYSTS


def run(cfg: dict, today: date, tmap: dict, names: dict, state_path: Path, csv_path: Path, log) -> dict:
    cfg = {**DEFAULTS, **cfg}
    cfg["analysts"] = load_followed(cfg)
    store = Store(state_path)
    first_time = not state_path.exists()
    collect, display = people_sets(cfg, store)
    m = Matcher(tmap, names, collect)
    col = Collector(cfg, store, m, collect, today, log)

    print(f"  {len(collect)} analysts searched ({sum(1 for i in collect.values() if i.get('auto'))} auto-followed)",
          flush=True)
    col.csv_import(csv_path)
    steps = [("top analysts (fast)", col.news_top), ("market-wide", col.news_market), ("analyst sites", col.news_sites),
             ("analysts", col.news_people),
             ("firms of followed analysts", lambda: col.news_firms(True)), ("covered stocks", col.news_pairs_recent),
             ("popular stocks", col.news_stocks_recent),
             ("history backfill", col.news_backfill), ("other firms", lambda: col.news_firms(False))]
    for label, fn in steps[:7]:
        print(f"  Google News: {label} ...", flush=True)
        fn()
    covered = sorted({t for _, t in col.pairs()})
    print(f"  APIs (FMP/Finnhub when a key is set) for {len(covered)} covered stocks ...", flush=True)
    col.fmp(covered)
    col.finnhub(covered)
    for label, fn in steps[7:]:
        print(f"  Google News: {label} ...", flush=True)
        fn()

    # attribution + performance -------------------------------------------------------------------------------------
    collect, display = people_sets(cfg, store)          # new names may have crossed the thresholds this run
    pairs = attribute(store, display)
    eff = effective_ratings(store.ratings)
    tick_count: dict[str, int] = {}
    for r, a, _ in pairs:
        w = 3 if display[a].get("pin") or display[a]["followed"] else 1
        tick_count[r["t"]] = tick_count.get(r["t"], 0) + w
    tickers = sorted(tick_count, key=lambda t: -tick_count[t])[:cfg["analyst_max_price_tickers"]]
    hist: dict[str, dict] = {}
    bench = None
    try:
        bench = prices.long_history("SPY")
    except Exception as ex:
        log(f"Analisten: SPY-koersen ontbreken ({ex})")
    deadline = time.monotonic() + 420                    # prices get their own few minutes after the news budget
    for t in tickers:
        if time.monotonic() > deadline:
            break
        try:
            h = prices.long_history(t)
            if h["d"]:
                hist[t] = h
        except Exception:
            pass

    rows_by: dict[str, list[dict]] = {}
    out_ratings = []
    for r, a, via in pairs:
        code = eff.get(id(r))
        row = {"d": r["d"], "t": r["t"], "f": r["f"], "a": a, "via": via, "r": r.get("r"), "code": code,
               "pr": r.get("pr"), "act": r.get("act"), "pt": r.get("pt"), "ppt": r.get("ppt"), "u": r.get("u"),
               "h": r.get("h"), "src": r.get("src")}
        row.update(measure(r, code, hist.get(r["t"]), bench, today))
        rows_by.setdefault(a, []).append(row)
        out_ratings.append(row)

    leaders = []
    for a, info in display.items():
        rows = rows_by.get(a, [])
        if not rows and not (info["followed"] or info.get("pin")):
            continue
        st = stats([x for x in rows if x.get("code")], cfg["analyst_min_ratings"])
        rows.sort(key=lambda x: x["d"])
        cur, last_pt, n_t = {}, {}, {}
        for x in rows:
            n_t[x["t"]] = n_t.get(x["t"], 0) + 1
            if x.get("pt"):
                last_pt[x["t"]] = x
            if x.get("code"):
                cur[x["t"]] = x
        mfirms = (store.mentions.get(a) or {}).get("firms", {})
        firm_now = firm_for(info, store.mentions.get(a), today.isoformat()) or \
            (max(mfirms, key=lambda f: mfirms[f][1]) if mfirms else "?")
        holdings = []
        for t, x in sorted(cur.items(), key=lambda kv: kv[1]["d"], reverse=True):
            last_px = hist[t]["c"][-1] if t in hist else None
            y = x if x.get("pt") else last_pt.get(t)          # the latest target on this stock, if within 12 months
            if y is not None and y is not x and (date.fromisoformat(x["d"]) - date.fromisoformat(y["d"])).days > 365:
                y = None
            pta = None
            if y is not None and y.get("pt"):
                pta = y.get("pta") or y["pt"] / split_factor(hist.get(t), y["d"])
            now = round(last_px / x["p0"] - 1, 4) if last_px and x.get("p0") else None
            sign = DIRECTION.get(x["code"], 0)
            holdings.append({"t": t, "code": x["code"], "d": x["d"], "act": x.get("act"), "pr": x.get("pr"),
                             "pt": round(pta, 2) if pta else None, "ptd": y["d"] if y is not None else None,
                             "p0": x.get("p0"), "px": last_px, "n": n_t.get(t, 0),
                             "up": round(pta / last_px - 1, 4) if pta and last_px else None,
                             "ret": x.get("ret"), "sret": x.get("sret"), "now": now,
                             "snow": round(sign * now, 4) if now is not None and sign else None,
                             "old": (today - date.fromisoformat(x["d"])).days > 365})
        pf = portfolio(rows, hist, bench, today) if rows else None
        leaders.append({"a": a, "f": firm_now, "firms": firm_names(info) or list(mfirms), "sec": info.get("sector", ""),
                        "fol": bool(info["followed"]), "pin": bool(info.get("pin")), "auto": bool(info.get("auto")),
                        "n_all": len(rows), "named": sum(1 for x in rows if x["via"] == "name"),
                        **st, "last": rows[-1] if rows else None, "cur": holdings[:250], "pf": pf})
    leaders.sort(key=lambda x: (x["score"] is None, -(x["score"] or 0), -x["n_all"]))
    store.meta["perf"] = {l["a"]: l["score"] for l in leaders if l["score"] is not None}

    # firm-level ratings nobody is attributed to: still shown in the feed (newest only)
    attributed = {id(r) for r, _, _ in pairs}
    loose_rows = []
    for r in [r for r in store.ratings if id(r) not in attributed][-1500:]:
        row = {"d": r["d"], "t": r["t"], "f": r["f"], "a": r.get("a"), "via": "", "r": r.get("r"), "code": eff.get(id(r)),
               "pr": r.get("pr"), "act": r.get("act"), "pt": r.get("pt"), "ppt": r.get("ppt"), "u": r.get("u"),
               "h": r.get("h"), "src": r.get("src")}
        if r["t"] in hist:
            row.update(measure(r, row["code"], hist[r["t"]], bench, today))
        loose_rows.append(row)
    feed = sorted(out_ratings, key=lambda x: x["d"])[-12000:] + loose_rows
    feed.sort(key=lambda x: x["d"], reverse=True)

    since = (today - timedelta(days=365 * 5)).isoformat()
    first_rating: dict[str, str] = {}
    for x in out_ratings:
        first_rating[x["t"]] = min(first_rating.get(x["t"], x["d"]), x["d"])
    px = {t: _weekly(h, max(since, (date.fromisoformat(first_rating[t]) - timedelta(days=90)).isoformat()))
          for t, h in hist.items() if t in first_rating}
    names_out = {t: (tmap.get(t) or {}).get("name", "") for t in {x["t"] for x in feed}}
    last_px = {t: h["c"][-1] for t, h in hist.items()}

    seen: dict[str, int] = {}
    for r in store.ratings:
        if r.get("a"):
            seen[r["a"]] = seen.get(r["a"], 0) + 1
    for a, mm in store.mentions.items():
        seen[a] = seen.get(a, 0) + mm.get("n", 0)

    # new ratings from followed / pinned analysts (for pushes)
    added = {id(r) for r in store.added}
    fresh = [x for (r, a, via), x in zip(pairs, out_ratings)
             if id(r) in added and (display[a]["followed"] or display[a].get("pin"))
             and (today - date.fromisoformat(x["d"])).days <= 3]

    top = top_analysts(leaders, cfg)
    followed_set = {a for a, i in display.items() if i["followed"] or i.get("pin")}
    early = early_signals(out_ratings, added, pairs, top, today, last_px, followed_set)

    store.meta["last_run"] = today.isoformat()
    seeding = first_time or not store.meta.get("pushed_once")
    store.meta["pushed_once"] = True
    store.save()
    srcs = {"news": True, "fmp": bool(os.environ.get("FMP_API_KEY")), "finnhub": bool(os.environ.get("FINNHUB_API_KEY")),
            "csv": csv_path.exists()}
    print(f"  {len(store.ratings)} ratings stored ({len(store.added)} new: {col.counts}), "
          f"{len(collect)} searched + {len(display) - len(collect)} discovered analysts, "
          f"{col.news_calls} searches ({col.net_calls} real requests), backfill left {store.meta.get('backfill_left')}",
          flush=True)
    return {"leaders": leaders, "feed": feed, "px": px, "names": names_out, "last": last_px,
            "seen": sorted(seen, key=lambda a: -seen[a])[:800],
            "info": {"total": len(store.ratings), "new": len(store.added), "counts": col.counts, "sources": srcs,
                     "backfill_left": store.meta.get("backfill_left"), "backfill_total": store.meta.get("backfill_total"),
                     "years": cfg["analyst_backfill_years"], "min_n": cfg["analyst_min_ratings"],
                     "searches": col.news_calls, "requests": col.net_calls,
                     "pinned": [a for a, i in display.items() if i.get("pin")],
                     "top": top,
                     "repo": os.environ.get("GITHUB_REPOSITORY", "")},
            "fresh": [] if seeding else fresh,
            "early": {"top": [], "clusters": []} if seeding else early}


def top_analysts(leaders: list[dict], cfg: dict) -> dict[str, float]:
    """name -> quality weight (0.3-1) for the analysts whose calls count as 'top' signals."""
    scored = [l for l in leaders if l.get("score") is not None]
    out = {}
    for i, l in enumerate(scored):
        if i < cfg["analyst_top_n"] or l["score"] >= cfg["analyst_top_score"]:
            out[l["a"]] = max(0.3, min(1.0, l["score"] / 100))
    for l in leaders:
        if l.get("pin") and l["a"] not in out:
            out[l["a"]] = max(0.3, min(1.0, (l.get("score") or 50) / 100))
    return out


def bullish(x: dict) -> bool:
    """A call worth acting on: upgrade / initiation at Buy, any Strong Buy, or a Buy with a raised target."""
    code = x.get("r") or x.get("code")
    if DIRECTION.get(code or "", 0) <= 0:
        return False
    return x.get("act") in ("up", "init", "pt_up") or code == "SB"


def early_signals(out_ratings: list[dict], added_ids: set, pairs: list, top: dict, today: date, last_px: dict,
                  followed: set, days: int = 14) -> dict:
    """New bullish calls from top analysts (not already pushed as followed) and clusters: 2+ top analysts bullish
    on the same stock within `days`, at least one of them new this run."""
    cut = (today - timedelta(days=days)).isoformat()
    new_top, recent = [], {}
    for (r, a, _), x in zip(pairs, out_ratings):
        if a not in top or x["d"] < cut:
            continue
        code = x.get("code")
        if DIRECTION.get(code or "", 0) > 0:
            cur = recent.setdefault(x["t"], {})
            if a not in cur or x["d"] > cur[a]["d"]:
                cur[a] = {**x, "new": id(r) in added_ids}
        if id(r) in added_ids and bullish(x) and a not in followed and (today - date.fromisoformat(x["d"])).days <= 3:
            new_top.append(x)
    clusters = []
    for t, by in recent.items():
        if len(by) >= 2 and any(v["new"] for v in by.values()):
            xs = sorted(by.values(), key=lambda v: -top[v["a"]])
            ups = [v["pta"] / last_px[t] - 1 for v in xs if v.get("pta") and last_px.get(t)]
            clusters.append({"t": t, "n": len(xs), "a": [f'{v["a"]} ({v["f"]})' for v in xs][:5],
                             "up": round(sum(ups) / len(ups), 4) if ups else None,
                             "w": round(sum(top[v["a"]] for v in xs), 2)})
    clusters.sort(key=lambda c: -c["w"])
    return {"top": sorted(new_top, key=lambda x: -top[x["a"]]), "clusters": clusters}


def push_lines(fresh: list[dict]) -> list[str]:
    out = []
    for x in fresh[:8]:
        what = {"up": "upgrade naar", "down": "downgrade naar", "init": "start met"}.get(x.get("act"), "")
        code = x.get("r") or x.get("code") or ""
        rating = ("⚡ " if code in STRONG else "") + LABEL.get(code, "")
        pt = f" · koersdoel ${x['pt']:g}" if x.get("pt") else ""
        up = f" ({x['up0'] * 100:+.0f}%)" if x.get("up0") is not None else ""
        out.append(re.sub(r"\s+", " ", f"{x['a']} ({x['f']}): {x['t']} {what} {rating}{pt}{up}").strip())
    return out
