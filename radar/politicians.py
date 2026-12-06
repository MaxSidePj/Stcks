"""US politicians' stock trades (STOCK Act), e.g. Nancy Pelosi.

Source: the official House Clerk disclosure site (free). Each year has a ZIP index of all filings; type "P" is a
Periodic Transaction Report (PTR) whose electronic PDF we parse. Paper/scanned filings are skipped.
The Senate site blocks automated access, so only House members are covered.

Caveat shown on the dashboard: members may report up to 45 days after the trade, and amounts are ranges.
"""
from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, datetime, timedelta

import cache
from radar import net

BASE = "https://disclosures-clerk.house.gov/public_disc"
TX_RX = re.compile(
    r"\((?P<ticker>[A-Z][A-Z0-9.]{0,6})\)\s*\[(?P<kind>ST|OP)\]\s*"
    r"(?P<type>P|S \(partial\)|S|E)\s+(?P<tdate>\d{2}/\d{2}/\d{4})\s+(?P<ndate>\d{2}/\d{2}/\d{4})\s+"
    r"(?:Spouse/DC\s+)?(?P<amount>Over \$[\d,]+|\$[\d,]+\s*-\s*\$[\d,]+|\$[\d,]+)")


def _iso(us: str) -> str:
    return datetime.strptime(us, "%m/%d/%Y").date().isoformat()


def amount_mid(text: str) -> float:
    nums = [float(n.replace(",", "")) for n in re.findall(r"\$([\d,]+)", text)]
    if not nums:
        return 0.0
    return nums[0] * 1.5 if text.startswith("Over") else sum(nums) / len(nums)


def parse_ptr(text: str) -> list[dict]:
    """Transactions in the text of one electronic PTR."""
    t = re.sub(r"\s+", " ", text.replace("\x00", ""))
    t = re.sub(r"Filing ID #\d+ ID Owner Asset Transaction Type Date Notification Date Amount Cap\. Gains > \$200\?", " ", t)
    out = []
    for m in TX_RX.finditer(t):
        typ = m["type"]
        prefix = t[max(0, m.start() - 160):m.start()]
        prefix = re.split(r"(?:Professionally managed account\.?|account\.|D: [^.]*\.|S O: [^>]*> \S+(?: \S+)?|F S: New|Gains > \$200\?)", prefix)[-1]
        own = list(re.finditer(r"(?:^|\s)(SP|JT|DC)\s", prefix))
        owner = own[-1][1] if own else "self"
        asset = prefix[own[-1].end():] if own else prefix
        out.append({"ticker": m["ticker"].replace(".", "-") if re.fullmatch(r"[A-Z]+\.[A-Z]", m["ticker"]) else m["ticker"],
                    "asset": asset.strip(" -")[-80:], "option": m["kind"] == "OP",
                    "type": "buy" if typ == "P" else "exchange" if typ == "E" else "sell",
                    "partial": "partial" in typ, "owner": owner,
                    "traded": _iso(m["tdate"]), "amount": m["amount"], "mid": amount_mid(m["amount"])})
    return out


def _index(year: int) -> list[dict]:
    def fetch():
        z = zipfile.ZipFile(io.BytesIO(net.get(f"{BASE}/financial-pdfs/{year}FD.zip", timeout=60)))
        root = ET.fromstring(z.read(f"{year}FD.xml"))
        rows = []
        for m in root:
            if m.findtext("FilingType") != "P":
                continue
            rows.append({"name": f"{m.findtext('First') or ''} {m.findtext('Last') or ''}".strip(),
                         "last": m.findtext("Last") or "", "district": m.findtext("StateDst") or "",
                         "filed": _iso(m.findtext("FilingDate")), "doc": m.findtext("DocID") or "", "year": year})
        return rows
    return cache.get(f"radar:house:{year}", 6, fetch)


def _ptr(year: int, doc: str) -> list[dict]:
    def fetch():
        from pypdf import PdfReader
        raw = net.get(f"{BASE}/ptr-pdfs/{year}/{doc}.pdf", timeout=60)
        text = " ".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(raw)).pages)
        return parse_ptr(text)
    return cache.get(f"radar:ptr:{doc}", 24 * 365, fetch)


def scan(cfg: dict, today: date, log) -> list[dict]:
    """All stock trades (not options/funds without a ticker) filed in the last `politicians_days` days."""
    days = cfg.get("politicians_days", 60)
    since = (today - timedelta(days=days)).isoformat()
    filings = []
    for year in sorted({today.year, (today - timedelta(days=days)).year}):
        try:
            filings += [f for f in _index(year) if f["filed"] >= since]
        except Exception as ex:
            log(f"House disclosures {year} unavailable: {ex}")
    trades, budget = [], cfg.get("politicians_max_pdfs", 120)
    for f in sorted(filings, key=lambda f: f["filed"], reverse=True):
        if not f["doc"].startswith("2"):          # 8xxxxx / 1xxxxxxx = scanned paper filing, no text layer
            continue
        if budget <= 0:
            break
        budget -= 1
        try:
            txs = _ptr(f["year"], f["doc"])
        except Exception as ex:
            log(f"PTR {f['name']} {f['doc']} unreadable: {ex}")
            continue
        url = f"{BASE}/ptr-pdfs/{f['year']}/{f['doc']}.pdf"
        trades += [{**t, "member": f["name"], "last": f["last"], "district": f["district"], "filed": f["filed"],
                    "doc": f["doc"], "url": url} for t in txs]
    return trades


def by_ticker(trades: list[dict]) -> dict[str, dict]:
    """Per ticker: which members bought / sold (stock only)."""
    idx: dict[str, dict] = {}
    for t in trades:
        e = idx.setdefault(t["ticker"], {"buyers": [], "sellers": [], "buy_mid": 0.0, "last": ""})
        who = t["member"]
        if t["type"] == "buy":
            if who not in e["buyers"]:
                e["buyers"].append(who)
            e["buy_mid"] += t["mid"]
        elif t["type"] == "sell" and who not in e["sellers"]:
            e["sellers"].append(who)
        e["last"] = max(e["last"], t["traded"])
    return idx


def followed(trades: list[dict], names: list[str]) -> list[dict]:
    low = [n.lower() for n in names]
    return [t for t in trades if any(n in t["member"].lower() for n in low)]
