"""Evolution of the numbers per quarter and per year, from the SEC XBRL "company facts" API (free, official).

Per company: revenue, net income, operating cash flow, capex and diluted shares per quarter, derived into
  * revenue growth year-over-year (latest quarter, previous quarter -> accelerating or slowing?)
  * revenue growth over the last fiscal years
  * trailing-12-month net margin and free cash flow, and whether profitability improves
  * share dilution year-over-year
10-Qs report cash flow year-to-date and 10-Ks only the full year, so quarters are derived from differences.
"""
from __future__ import annotations

import json
from datetime import date

import cache
from radar import net

CONCEPTS = {
    "revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "RevenuesNetOfInterestExpense",
                "Revenue", "RevenueFromContractsWithCustomers"],                       # last two: IFRS (20-F filers)
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
    "op_cf": ["NetCashProvidedByUsedInOperatingActivities", "CashFlowsFromUsedInOperatingActivities"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"],
    "shares": ["WeightedAverageNumberOfDilutedSharesOutstanding"],
}


def _days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def quarters(facts: list[dict]) -> dict[str, float]:
    """XBRL duration facts (USD) -> {quarter end date: value for that 3-month period}."""
    best: dict[tuple, dict] = {}
    for f in facts:
        if "start" not in f or f.get("form", "")[:4] not in ("10-Q", "10-K", "20-F", "40-F"):
            continue
        k = (f["start"], f["end"])
        if k not in best or f.get("filed", "") > best[k].get("filed", ""):
            best[k] = f
    q: dict[str, float] = {}
    for (s, e), f in best.items():                     # direct 3-month facts
        if 80 <= _days(s, e) <= 100:
            q[e] = f["val"]
    by_start: dict[str, list] = {}
    for (s, e), f in best.items():
        by_start.setdefault(s, []).append((e, f["val"]))
    for s, rows in by_start.items():                   # year-to-date chains: 3M, 6M, 9M, 12M from the same start
        rows.sort()
        prev_end, prev_val = s, 0.0
        for e, v in rows:
            span = _days(prev_end, e)
            if 80 <= span <= 100 and e not in q and _days(s, e) <= 380:
                q[e] = v - prev_val
            if _days(s, e) <= 380:
                prev_end, prev_val = e, v
    return dict(sorted(q.items()))


def annual(facts: list[dict]) -> dict[str, float]:
    best: dict[str, dict] = {}
    for f in facts:
        if "start" in f and 350 <= _days(f["start"], f["end"]) <= 380 and f.get("form", "")[:4] in ("10-K", "20-F", "40-F"):
            if f["end"] not in best or f.get("filed", "") > best[f["end"]].get("filed", ""):
                best[f["end"]] = f
    return {e: f["val"] for e, f in sorted(best.items())}


def _series(gaap: dict, key: str) -> tuple[dict, dict]:
    """First concept that has recent data (companies switch concepts over time)."""
    best = ({}, {})
    for c in CONCEPTS[key]:
        units = (gaap.get(c) or {}).get("units", {})
        facts = units.get("USD") or units.get("EUR") or units.get("shares") or next(iter(units.values()), [])
        if facts:
            q, a = quarters(facts), annual(facts)
            newest = max([*q, *a] or [""])
            if newest and newest > max([*best[0], *best[1]] or [""]):
                best = (q, a)
    return best


def dilution(gaap: dict) -> float | None:
    """Diluted share count now vs a year ago. Averages are not additive, so no YTD differences here."""
    for c in CONCEPTS["shares"]:
        facts = ((gaap.get(c) or {}).get("units") or {}).get("shares") or []
        per_end: dict[str, dict] = {}
        for f in facts:
            if "start" not in f:
                continue
            span = _days(f["start"], f["end"])
            old = per_end.get(f["end"])
            # prefer the 3-month figure, then the newest filing
            if old is None:
                per_end[f["end"]] = f
                continue
            old_span = abs(_days(old["start"], old["end"]) - 91)
            if abs(span - 91) < old_span or (abs(span - 91) == old_span and f.get("filed", "") > old.get("filed", "")):
                per_end[f["end"]] = f
        ends = sorted(per_end)
        if not ends:
            continue
        prev = next((x for x in reversed(ends) if 350 <= _days(x, ends[-1]) <= 380), None)
        if prev and per_end[prev]["val"]:
            return per_end[ends[-1]]["val"] / per_end[prev]["val"] - 1
    return None


def _yoy(q: dict[str, float], i: int) -> float | None:
    """Growth of the i-th most recent quarter vs the same quarter a year earlier."""
    ends = sorted(q)
    if len(ends) <= i:
        return None
    e = ends[-1 - i]
    prev = next((x for x in reversed(ends) if 350 <= _days(x, e) <= 380), None)
    if prev is None or not q[prev] or q[prev] <= 0:
        return None
    return q[e] / q[prev] - 1


def _ttm(q: dict[str, float], upto: int = 0) -> float | None:
    ends = sorted(q)
    if upto:
        ends = ends[:-upto]
    last4 = ends[-4:]
    if len(last4) < 4 or _days(last4[0], last4[-1]) > 290:
        return None
    return sum(q[e] for e in last4)


def summarize(facts_json: dict) -> dict:
    allf = facts_json.get("facts") or {}
    gaap = {**(allf.get("ifrs-full") or {}), **(allf.get("us-gaap") or {})}
    rev_q, rev_a = _series(gaap, "revenue")
    ni_q, _ = _series(gaap, "net_income")
    cf_q, _ = _series(gaap, "op_cf")
    cx_q, _ = _series(gaap, "capex")
    if not rev_q and not ni_q and not rev_a:
        return {}
    out: dict = {"last_q": max(rev_q or ni_q or rev_a)}
    out["rev_yoy"], out["rev_yoy_prev"] = _yoy(rev_q, 0), _yoy(rev_q, 1)
    if out["rev_yoy"] is not None and out["rev_yoy_prev"] is not None:
        out["accel"] = out["rev_yoy"] - out["rev_yoy_prev"]
    years = sorted(rev_a)[-4:]
    out["rev_years"] = [{"y": e[:4], "v": rev_a[e]} for e in years]
    if len(years) >= 2 and rev_a[years[-2]] > 0:
        out["rev_fy_growth"] = rev_a[years[-1]] / rev_a[years[-2]] - 1
    rev_ttm, rev_ttm_prev = _ttm(rev_q), _ttm(rev_q, 4)
    ni_ttm, ni_ttm_prev = _ttm(ni_q), _ttm(ni_q, 4)
    out["rev_ttm"], out["ni_ttm"] = rev_ttm, ni_ttm
    if rev_ttm and ni_ttm is not None:
        out["margin"] = ni_ttm / rev_ttm
    if rev_ttm_prev and ni_ttm_prev is not None:
        out["margin_prev"] = ni_ttm_prev / rev_ttm_prev
    cf, cx = _ttm(cf_q), _ttm(cx_q) or 0.0
    if cf is not None:
        out["fcf_ttm"] = cf - cx
        if rev_ttm:
            out["fcf_margin"] = (cf - cx) / rev_ttm
    out["turned_profitable"] = bool(ni_ttm is not None and ni_ttm_prev is not None and ni_ttm > 0 >= ni_ttm_prev)
    d = dilution(gaap)
    if d is not None:
        out["dilution"] = d
    out["rev_quarters"] = [{"q": e, "v": rev_q[e]} for e in sorted(rev_q)[-8:]]
    return out


def get(cik: int) -> dict:
    def fetch():
        raw = json.loads(net.sec_get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json", timeout=90))
        return summarize(raw)
    try:
        return cache.get(f"radar:fund:{cik}", 24, fetch)
    except Exception:
        return {}


def points(f: dict) -> tuple[float, list[str], list[str]]:
    """Score contribution (-8..+10) plus readable reasons and risks."""
    if not f or (date.today() - date.fromisoformat(f["last_q"])).days > 450:
        return 0, [], []                                # no (recent) XBRL numbers: neutral
    p, why, risks = 0.0, [], []
    g, acc = f.get("rev_yoy"), f.get("accel")
    if g is not None:
        if g >= 0.25:
            p += 4
        elif g >= 0.10:
            p += 2
        elif g < 0:
            p -= 3
        txt = f"Omzet {g:+.0%} j/j (laatste kwartaal)"
        if acc is not None and abs(acc) >= 0.05:
            txt += f", {'versnelt' if acc > 0 else 'vertraagt'} ({f['rev_yoy_prev']:+.0%} het kwartaal ervoor)"
            p += 3 if acc > 0 and g > 0 else -1 if acc < 0 else 0
        (why if g >= 0.10 or (acc or 0) > 0.05 else risks if g < 0 else why).append(txt)
    if f.get("turned_profitable"):
        p += 3
        why.append("Net winstgevend geworden (laatste 12 maanden)")
    elif f.get("margin") is not None and f.get("margin_prev") is not None and f["margin"] - f["margin_prev"] >= 0.05:
        p += 2
        why.append(f"Nettomarge verbetert: {f['margin_prev']:.0%} → {f['margin']:.0%}")
    if (f.get("fcf_margin") or 0) >= 0.10:
        p += 1
        why.append(f"Sterke vrije kasstroom ({f['fcf_margin']:.0%} van de omzet)")
    d = f.get("dilution")
    if d is not None and d >= 0.10:
        p -= 4
        risks.append(f"Verwatering: {d:+.0%} meer aandelen dan een jaar geleden")
    return max(-8, min(10, p)), why, risks
