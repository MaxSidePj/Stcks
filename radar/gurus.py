"""Famous investors via their quarterly 13F holdings report (e.g. Stan Druckenmiller / Duquesne Family Office).

A 13F lists every US-listed long position (and calls/puts) at quarter end; it is filed up to 45 days later.
We compare the two most recent reports: new, added, reduced and sold positions.
Configure in config.json -> "radar" -> "gurus": {"Display name": CIK}.
"""
from __future__ import annotations

import json
import re
import statistics

import cache
from radar import net, sec

DEFAULT_GURUS = {"Stan Druckenmiller (Duquesne)": 1536411}


def _filings(cik: int) -> list[dict]:
    sub = cache.get(f"radar:sub:{cik}", 12,
                    lambda: json.loads(net.sec_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")))
    r = sub.get("filings", {}).get("recent", {})
    out = [{"accn": r["accessionNumber"][i], "filed": r["filingDate"][i], "period": r["reportDate"][i]}
           for i, f in enumerate(r.get("form", [])) if f == "13F-HR"]
    return out, sub.get("name", "")


def _holdings(cik: int, accn: str) -> dict:
    """{key: position} for one 13F (cached forever: filings never change)."""
    base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accn.replace('-', '')}"

    def fetch():
        items = json.loads(net.sec_get(base + "/index.json"))["directory"]["item"]
        xml = next(i["name"] for i in items if i["name"].lower().endswith(".xml") and i["name"] != "primary_doc.xml")
        x = net.sec_get(f"{base}/{xml}").decode("utf-8", "replace")
        rows = []
        for t in re.findall(r"<(?:\w+:)?infoTable>(.*?)</(?:\w+:)?infoTable>", x, re.S):
            g = lambda tag: (re.search(rf"<(?:\w+:)?{tag}>\s*([^<]*)", t) or [None, ""])[1].strip()  # noqa: E731
            try:
                rows.append({"name": g("nameOfIssuer"), "cusip": g("cusip"), "cls": g("titleOfClass"),
                             "pc": g("putCall").title(), "value": float(g("value") or 0),
                             "shares": float(g("sshPrnamt") or 0)})
            except ValueError:
                continue
        # since 2023 values should be in dollars, but some filers still report thousands
        implied = [r["value"] / r["shares"] for r in rows if r["shares"] and not r["pc"]]
        mult = 1000 if implied and statistics.median(implied) < 1 else 1
        agg: dict[str, dict] = {}
        for r in rows:
            k = f"{r['cusip']}|{r['pc']}"
            a = agg.setdefault(k, {**r, "value": 0.0, "shares": 0.0})
            a["value"] += r["value"] * mult
            a["shares"] += r["shares"]
        return agg
    return cache.get(f"radar:13f:{accn}", 24 * 365, fetch)


# 13F issuer names are truncated/abbreviated ("Seagate Technology Hldngs Pl", "Barrick Mng Corp")
ABBR = {"hldngs": "holdings", "hldgs": "holdings", "hldg": "holding", "mng": "mining", "inds": "industries",
        "airls": "airlines", "techn": "technologies", "tech": "technologies", "intl": "international", "corp": "",
        "grp": "group", "pharm": "pharmaceuticals", "pharmaceutica": "pharmaceuticals", "svcs": "services",
        "sys": "systems", "bancorp": "bancorp", "cos": "", "del": "", "new": "", "pl": "", "plc": "", "ltd": "",
        "com": "", "company": "", "sa": "", "nv": "", "inc": "", "co": "", "the": "", "s": ""}


def _ticker(name: str, names: dict, prefix_idx: dict) -> str | None:
    for key in (sec.norm_name(name), sec.norm_name(name, keep_sector_words=True)):
        if key in names:
            return names[key]["ticker"]
    words = [ABBR.get(w, w) for w in re.sub(r"[^a-z0-9 ]+", " ", name.lower().replace("&amp;", "&")).split()]
    words = [w for w in words if w]
    for n in (3, 2, 1):                         # unique company whose name starts with the same words
        if len(words) >= n and (n > 1 or len(words[0]) >= 6):
            hit = prefix_idx.get(" ".join(words[:n]))
            if hit and hit != "AMBIGUOUS":
                # every remaining 13F word must also appear (abbreviated) in the matched name: "centy fox" !~ "capital"
                theirs = hit[1].split()
                if all(any(v[:3] == w[:3] for v in theirs) for w in words if len(w) >= 3):
                    return hit[0]
    return None


def _prefix_index(names: dict) -> dict:
    idx: dict[str, str] = {}
    for key, co in names.items():
        w = key.split()
        for n in (1, 2, 3):
            if len(w) >= n:
                p = " ".join(w[:n])
                full = sec.norm_name(co["name"], keep_sector_words=True)
                idx[p] = (co["ticker"], full) if idx.get(p) in (None,) or idx[p][0] == co["ticker"] else "AMBIGUOUS"
    return idx


def compare(cur: dict, prev: dict) -> list[dict]:
    total = sum(p["value"] for p in cur.values()) or 1
    out = []
    for k, p in cur.items():
        old = prev.get(k)
        if not old:
            change, pct = "new", None
        else:
            pct = p["shares"] / old["shares"] - 1 if old["shares"] else None
            change = "added" if (pct or 0) >= 0.2 else "reduced" if (pct or 0) <= -0.2 else "held"
        out.append({**p, "weight": p["value"] / total, "change": change, "chg_pct": pct})
    for k, old in prev.items():
        if k not in cur:
            out.append({**old, "value": 0.0, "weight": 0.0, "change": "sold", "chg_pct": -1.0,
                        "old_value": old["value"]})
    return sorted(out, key=lambda p: -(p["value"] or p.get("old_value", 0)))


def load(cfg: dict, names: dict, log) -> list[dict]:
    reports, prefix_idx = [], _prefix_index(names)
    for label, spec in (cfg.get("gurus") or DEFAULT_GURUS).items():
        # "Name": CIK  or  "Name": {"cik": CIK, "score": false}  (score false = show on dashboard, ignore in score:
        # useful for giant banks such as Goldman Sachs whose 13F mostly reflects client flows)
        cik, scored = (spec.get("cik"), spec.get("score", True)) if isinstance(spec, dict) else (spec, True)
        try:
            fl, filer = _filings(int(cik))
            if len(fl) < 1:
                continue
            cur = _holdings(int(cik), fl[0]["accn"])
            prev = _holdings(int(cik), fl[1]["accn"]) if len(fl) > 1 else {}
        except Exception as ex:
            log(f"13F {label} unavailable: {ex}")
            continue
        pos = compare(cur, prev)
        for p in pos:
            p["ticker"] = _ticker(p["name"], names, prefix_idx)
        reports.append({"guru": label, "cik": int(cik), "filer": filer, "score": scored, "accn": fl[0]["accn"], "filed": fl[0]["filed"],
                        "period": fl[0]["period"], "prev_period": fl[1]["period"] if len(fl) > 1 else None,
                        "total": sum(p["value"] for p in pos), "positions": pos})
    return reports


def by_ticker(reports: list[dict]) -> dict[str, list[dict]]:
    idx: dict[str, list[dict]] = {}
    for r in reports:
        for p in r["positions"]:
            if p["ticker"]:
                idx.setdefault(p["ticker"], []).append({"guru": r["guru"], "period": r["period"], "change": p["change"],
                                                        "weight": p["weight"], "value": p["value"], "pc": p["pc"],
                                                        "chg_pct": p["chg_pct"], "score": r.get("score", True)})
    return idx


def summary(r: dict, n: int = 6) -> str:
    """Push text for a newly filed 13F."""
    longs = [p for p in r["positions"] if not p["pc"]]
    pick = lambda ch: ", ".join(p["ticker"] or p["name"][:18] for p in longs if p["change"] == ch)  # noqa: E731
    lines = [f"Portefeuille per {r['period']} (gepubliceerd {r['filed']}), ${r['total'] / 1e9:.2f}B"]
    for ch, lbl in (("new", "🆕 Nieuw"), ("added", "➕ Bijgekocht"), ("reduced", "➖ Afgebouwd"), ("sold", "❌ Verkocht")):
        names = pick(ch).split(", ")
        if names != [""]:
            lines.append(f"{lbl}: {', '.join(names[:n])}" + (f" +{len(names) - n}" if len(names) > n else ""))
    return "\n".join(lines)
