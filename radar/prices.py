"""Price behaviour: has the market already run up ahead of the event?"""
from __future__ import annotations

import time
import urllib.parse

import cache
from radar import net


def history(symbol: str) -> dict:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?range=1y&interval=1d"

    def fetch():
        r = net.get_json(url)["chart"]["result"][0]
        q = r["indicators"]["quote"][0]
        rows = [(c, v) for c, v in zip(q.get("close", []), q.get("volume", [])) if c]
        return {"closes": [round(c, 4) for c, _ in rows], "volumes": [v or 0 for _, v in rows],
                "currency": r["meta"].get("currency"), "price": r["meta"].get("regularMarketPrice")}
    data = cache.get(f"radar:yahoo:{symbol}", 6, fetch)
    time.sleep(0.25)
    return data


def _ret(closes: list[float], n: int) -> float | None:
    return closes[-1] / closes[-1 - n] - 1 if len(closes) > n and closes[-1 - n] else None


def stats(symbol: str) -> dict:
    try:
        h = history(symbol.replace(".", "-") if "." in symbol and len(symbol.split(".")[1]) == 1 else symbol)
    except Exception:
        return {}
    c, v = h["closes"], h["volumes"]
    if len(c) < 30:
        return {}
    price = h.get("price") or c[-1]
    hi, lo = max(c), min(c)
    vol_recent = sum(v[-5:]) / 5 if len(v) >= 5 else None
    vol_base = sum(v[-65:-5]) / max(1, len(v[-65:-5])) if len(v) >= 30 else None
    return {
        "price": price, "currency": h.get("currency"),
        "r1m": _ret(c, 21), "r3m": _ret(c, 63), "r6m": _ret(c, 126),
        "from_high": price / hi - 1 if hi else None, "from_low": price / lo - 1 if lo else None,
        "vol_ratio": vol_recent / vol_base if vol_recent and vol_base else None,
        "spark": [round(x, 3) for x in c[-90:]],
    }
