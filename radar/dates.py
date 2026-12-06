"""Turn the date language companies use in filings/press releases into date windows.

"PDUFA target action date of September 17, 2027"      -> 2027-09-17 .. 2027-09-17
"topline data expected in the first half of 2027"      -> 2027-01-01 .. 2027-06-30
"results anticipated in Q2 2027" / "2Q27" / "mid-2027" -> quarter / mid-year windows
"""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})
MONTHS["sept"] = 9
MON = r"(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)\.?"
YEAR = r"(20[2-4]\d)"
ORD = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4}


def _end_of_month(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def _q(y: int, q: int) -> tuple[date, date]:
    return date(y, 3 * q - 2, 1), _end_of_month(y, 3 * q)


def _h(y: int, h: int) -> tuple[date, date]:
    return (date(y, 1, 1), date(y, 6, 30)) if h == 1 else (date(y, 7, 1), date(y, 12, 31))


# (regex, converter) - order matters: most precise first; matched spans are blanked out
PATTERNS: list[tuple[str, callable]] = [
    (MON + r"\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+" + YEAR,
     lambda m: (lambda d: (d, d))(date(int(m[3]), MONTHS[m[1].lower()], int(m[2])))),
    (r"(\d{1,2})\s+" + MON + r",?\s+" + YEAR,
     lambda m: (lambda d: (d, d))(date(int(m[3]), MONTHS[m[2].lower()], int(m[1])))),
    (r"\b(first|second|third|fourth|1st|2nd|3rd|4th)\s+(?:calendar\s+)?quarter\s+(?:of\s+)?(?:fiscal\s+(?:year\s+)?)?" + YEAR,
     lambda m: _q(int(m[2]), ORD[m[1].lower()])),
    (r"\bq([1-4])\s*[' ]?\s*" + YEAR, lambda m: _q(int(m[2]), int(m[1]))),
    (r"\b([1-4])q\s*[' ]?(\d{2})\b", lambda m: _q(2000 + int(m[2]), int(m[1]))),
    (r"\b(first|second|1st|2nd)\s+half\s+(?:of\s+)?" + YEAR, lambda m: _h(int(m[2]), ORD[m[1].lower()])),
    (r"\b(?:h([12])|([12])h)\s*[' ]?\s*" + YEAR, lambda m: _h(int(m[3]), int(m[1] or m[2]))),
    (r"\bmid[- ](?:year\s+)?" + YEAR, lambda m: (date(int(m[1]), 5, 1), date(int(m[1]), 8, 31))),
    (r"\b(?:early|beginning of)\s+" + YEAR, lambda m: (date(int(m[1]), 1, 1), date(int(m[1]), 4, 30))),
    (r"\b(?:late|end of|year[- ]end)\s+" + YEAR, lambda m: (date(int(m[1]), 9, 1), date(int(m[1]), 12, 31))),
    (r"\b(?:by\s+)?(?:the\s+)?end\s+of\s+(?:the\s+)?(?:year|calendar year)\s+" + YEAR,
     lambda m: (date(int(m[1]), 9, 1), date(int(m[1]), 12, 31))),
    (r"\b(?:in|during)\s+" + MON + r",?\s+" + YEAR,
     lambda m: (date(int(m[2]), MONTHS[m[1].lower()], 1), _end_of_month(int(m[2]), MONTHS[m[1].lower()]))),
    (r"\b(?:in|during|throughout)\s+(?:calendar\s+)?(?:year\s+)?" + YEAR + r"\b(?!\s*(?:and|through|to)\b)",
     lambda m: (date(int(m[1]), 1, 1), date(int(m[1]), 12, 31))),
]
COMPILED = [(re.compile(p, re.I), f) for p, f in PATTERNS]


def windows(text: str, today: date, horizon_days: int = 450, grace_days: int = 0) -> list[dict]:
    """Every future date window mentioned in text (window end >= today - grace)."""
    out, s = [], text
    for rx, conv in COMPILED:
        for m in rx.finditer(s):
            try:
                start, end = conv(m)
            except (ValueError, KeyError):
                continue
            if end < today - timedelta(days=grace_days) or start > today + timedelta(days=horizon_days):
                continue
            out.append({"start": start.isoformat(), "end": end.isoformat(), "text": m.group(0).strip(),
                        "exact": start == end, "pos": m.start()})
        s = rx.sub(lambda m: " " * len(m.group(0)), s)  # don't match the same span with a vaguer pattern
    return sorted(out, key=lambda w: w["pos"])


def midpoint(w: dict) -> date:
    a, b = date.fromisoformat(w["start"]), date.fromisoformat(w["end"])
    return a + (b - a) / 2


def label(w: dict | None) -> str:
    if not w:
        return "datum onbekend"
    a, b = date.fromisoformat(w["start"]), date.fromisoformat(w["end"])
    if a == b:
        return a.strftime("%d %b %Y")
    if a.month == b.month and a.year == b.year:
        return a.strftime("%b %Y")
    return f"{a.strftime('%b')}–{b.strftime('%b %Y')}"
