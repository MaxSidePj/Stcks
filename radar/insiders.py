"""Market-wide insider buying (the "Finviz insiders" idea): officers and directors buying their OWN stock on the open market.

Source: OpenInsider (free, built on SEC Form 4). Two lists:
  * latest cluster buys      - several insiders of the same company bought within a few days
  * CEO / CFO purchases      - the people who know the business best, >= $100k
Academic research consistently finds cluster buys and CEO/CFO purchases to be the most informative insider trades.
Sells are ignored on purpose: insiders sell for many reasons (taxes, a house), they only buy for one.
"""
from __future__ import annotations

import html
import re

import cache
from radar import net

CLUSTER_URL = "http://openinsider.com/latest-cluster-buys"
CEO_CFO_URL = ("http://openinsider.com/screener?fd=21&xp=1&vl=100&isceo=1&iscfo=1&cnt=200&sortcol=0")


def _num(s: str) -> float:
    s = s.replace("$", "").replace(",", "").replace("+", "").replace("%", "").strip()
    try:
        return float(s)
    except ValueError:
        return 0.0


TAG = re.compile(r"""<(?:[^>"']|"[^"]*"|'[^']*')*>""")   # tags whose quoted attributes contain '>' (chart tooltips)


def parse_table(raw: str) -> list[dict]:
    """OpenInsider 'tinytable' -> list of {column header: cell text}."""
    i = raw.find('class="tinytable"')
    if i < 0:
        return []
    t = raw[i:raw.find("</table>", i)]
    heads = [html.unescape(h).replace("\xa0", " ").strip() for h in re.findall(r"<h3>(.*?)</h3>", t)]
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t[t.find("<tbody"):], re.S):
        cells = [html.unescape(TAG.sub(" ", c)).replace("\xa0", " ").strip()
                 for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if len(cells) == len(heads):
            out.append({h: re.sub(r"\s+", " ", c) for h, c in zip(heads, cells)})
    return out


def _fetch(url: str) -> list[dict]:
    return cache.get(f"radar:oi:{url}", 3, lambda: parse_table(net.get(url, timeout=40).decode("utf-8", "replace")))


def combine(cluster_rows: list[dict], ceo_rows: list[dict]) -> dict[str, dict]:
    """One signal per ticker: how many insiders, how much money, which titles."""
    out: dict[str, dict] = {}

    def entry(r):
        t = r.get("Ticker", "").strip().upper()
        if not t or not r.get("Trade Type", "").startswith("P"):
            return None
        e = out.setdefault(t, {"ticker": t, "name": r.get("Company Name", ""), "insiders": 0, "value": 0.0,
                               "titles": [], "people": [], "date": "", "delta_own": 0.0, "cluster": False,
                               "industry": r.get("Industry", ""), "url": f"http://openinsider.com/{t}"})
        e["date"] = max(e["date"], r.get("Trade Date", ""))
        e["delta_own"] = max(e["delta_own"], _num(r.get("ΔOwn", "")))
        return e

    for r in cluster_rows:
        e = entry(r)
        if e:
            e["cluster"] = True
            e["insiders"] = max(e["insiders"], int(_num(r.get("Ins", "0"))))
            e["value"] = max(e["value"], _num(r.get("Value", "")))
    for r in ceo_rows:
        e = entry(r)
        if not e:
            continue
        person = r.get("Insider Name", "")
        if person not in e["people"]:
            e["people"].append(person)
            e["titles"].append(r.get("Title", ""))
            if not e["cluster"]:
                e["value"] += _num(r.get("Value", ""))
        e["insiders"] = max(e["insiders"], len(e["people"]))
        e["ceo"] = e.get("ceo") or bool(re.search(r"\bCEO\b|Chief Exec|Pres", r.get("Title", ""), re.I))
        e["cfo"] = e.get("cfo") or bool(re.search(r"\bCFO\b|Chief Fin", r.get("Title", ""), re.I))
    return out


def strength(e: dict) -> int:
    """0-10: how strong is this insider-buying signal on its own?"""
    s = 0
    s += 4 if e["insiders"] >= 4 else 3 if e["insiders"] >= 3 else 2 if e["insiders"] >= 2 else 0
    s += 3 if e["value"] >= 1_000_000 else 2 if e["value"] >= 250_000 else 1 if e["value"] >= 100_000 else 0
    s += 2 if e.get("ceo") or e.get("cfo") else 0
    s += 1 if e["delta_own"] >= 10 else 0          # bought >= 10% more shares than they already had
    return min(10, s)


def scan(log) -> dict[str, dict]:
    rows = {}
    for label, url in (("cluster", CLUSTER_URL), ("ceo/cfo", CEO_CFO_URL)):
        try:
            rows[label] = _fetch(url)
        except Exception as ex:
            log(f"OpenInsider {label} unavailable: {ex}")
            rows[label] = []
    sig = combine(rows["cluster"], rows["ceo/cfo"])
    for e in sig.values():
        e["strength"] = strength(e)
    return sig
