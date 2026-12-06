"""Track record: does a signal actually make money? Every signal is logged with its price on the day it appeared;
after 1, 3 and 6 months the return is frozen and compared with the S&P 500 (SPY) over the same period.

Signal kinds: catalyst (radar alert), insider (cluster / CEO-CFO buy), politician (House member bought),
guru (famous investor opened/added a position), media (stock mentioned by 2+ media sources).
Stored in state/track.json (committed by the workflow, so the history survives).
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

HORIZONS = {"r1m": 30, "r3m": 91, "r6m": 182}
KIND_LABEL = {"catalyst": "Catalyst-alerts", "insider": "Insider-aankopen", "politician": "Politici-aankopen",
              "guru": "Bekende beleggers (13F)", "media": "Media-buzz (2+ bronnen)"}
DEDUPE_DAYS = 30
BENCH = "SPY"


def load(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    data.setdefault("signals", [])
    return data


def save(path: Path, data: dict) -> None:
    data["signals"] = data["signals"][-4000:]
    path.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")


def record(data: dict, kind: str, ticker: str, price: float | None, bench: float | None, today: date,
           score: float | None = None, note: str = "") -> bool:
    """Add a signal unless the same kind+ticker was logged in the last DEDUPE_DAYS days."""
    if not price or not bench or not ticker:
        return False
    for s in reversed(data["signals"]):
        if s["k"] == kind and s["t"] == ticker and (today - date.fromisoformat(s["d"])).days < DEDUPE_DAYS:
            return False
    data["signals"].append({"k": kind, "t": ticker, "d": today.isoformat(), "p": price, "b": bench,
                            "s": score, "n": note[:120]})
    return True


def update(data: dict, prices: dict[str, float], bench: float | None, today: date) -> None:
    """Freeze returns once a horizon is reached. `prices` = current price per ticker (only open signals needed)."""
    for s in data["signals"]:
        age = (today - date.fromisoformat(s["d"])).days
        p = prices.get(s["t"])
        if not p or not bench:
            continue
        ret, bret = p / s["p"] - 1, bench / s["b"] - 1
        if age >= 1:                                                   # live, until the last horizon is frozen
            s["now"], s["xnow"] = round(ret, 4), round(ret - bret, 4)
        for key, days in HORIZONS.items():
            if age >= days and key not in s:
                s[key], s["x" + key] = round(ret, 4), round(ret - bret, 4)


def open_tickers(data: dict, today: date) -> set[str]:
    """Tickers that still need a price: younger than the longest horizon (+ a little slack)."""
    longest = max(HORIZONS.values())
    return {s["t"] for s in data["signals"] if (today - date.fromisoformat(s["d"])).days <= longest + 7}


def summary(data: dict) -> list[dict]:
    """Per signal kind and horizon: count, hit rate (beat SPY) and average excess return."""
    out = []
    for kind in KIND_LABEL:
        sig = [s for s in data["signals"] if s["k"] == kind]
        row = {"kind": kind, "label": KIND_LABEL[kind], "n": len(sig)}
        for key in ("now", *HORIZONS):
            xs = [s["x" + key] for s in sig if ("x" + key) in s]
            if xs:
                row[key] = {"n": len(xs), "hit": sum(1 for x in xs if x > 0) / len(xs), "avg": sum(xs) / len(xs)}
        out.append(row)
    return out
