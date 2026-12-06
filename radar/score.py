"""Radar score 0-100: how attractive is it to be in BEFORE this event?

  catalyst   - kind of event (FDA decision > readout > ... ) x timing sweet spot (2 weeks - 4 months)
  size       - small/mid caps move most on one event; mega caps barely
  priced-in  - stock has NOT run up yet and few headlines = the public is not on it yet
  conviction - insiders buying with their own money, several catalysts stacking
"""
from __future__ import annotations

from datetime import date

from radar import dates, fundamentals
from radar.catalysts import KINDS, WEIGHT

BINARY = {"fda", "adcom", "readout", "trial", "eu"}
SOURCE_TRUST = {"SEC": 1.0, "ClinicalTrials.gov": 0.85, "Nieuws": 0.7}


def timing(c: dict, today: date) -> float:
    w = c.get("window")
    if not w:
        seen = date.fromisoformat(c["seen"]) if c.get("seen") else today
        age = (today - seen).days
        return 0.9 if age <= 14 else 0.6 if age <= 45 else 0.3
    days = (dates.midpoint(w) - today).days
    if date.fromisoformat(w["start"]) <= today:
        return 0.85            # inside the window: could land any day
    if days <= 14:
        return 0.9
    if days <= 120:
        return 1.0             # sweet spot: early enough to position, close enough to matter
    if days <= 240:
        return 0.7
    return 0.4


def catalyst_points(c: dict, today: date) -> float:
    trust = next((v for k, v in SOURCE_TRUST.items() if c["source"].startswith(k)), 0.7)
    precise = 1.0 if (c.get("window") or {}).get("exact") else 0.92
    return WEIGHT[c["kind"]] * timing(c, today) * trust * (precise if c.get("window") else 1.0)


def dedupe(cats: list[dict]) -> list[dict]:
    """Same event mentioned in several filings/headlines -> keep the best-sourced one."""
    best: dict[tuple, dict] = {}
    for c in cats:
        w = c.get("window") or {}
        key = (c["kind"], w.get("start", "")[:7], w.get("end", "")[:7]) if w else (c["kind"], c["evidence"][:60])
        prev = best.get(key)
        if not prev or (c["source"].startswith("SEC") and not prev["source"].startswith("SEC")) or \
                (c["source"][:3] == prev["source"][:3] and (c.get("seen") or "") > (prev.get("seen") or "")):
            if prev:
                c.setdefault("also", []).append(prev["url"])
            best[key] = c
    return list(best.values())


def score(cand: dict, today: date) -> dict:
    cats = sorted(cand["catalysts"], key=lambda c: -catalyst_points(c, today))
    cand["catalysts"] = cats
    why, risks, parts = [], [], {}
    top = cats[0]
    parts["catalyst"] = catalyst_points(top, today)
    why.append(f"{KINDS[top['kind']]} · {dates.label(top.get('window'))}")
    kinds = {c["kind"] for c in cats[1:]} - {top["kind"]}
    parts["stack"] = min(10, 4 * len(kinds) + (2 if len(cats) > 1 else 0))
    if kinds:
        why.append("Meerdere catalysts: " + ", ".join(KINDS[k].split(" (")[0] for k in sorted(kinds)))

    mcap = cand.get("mcap")
    if mcap is None:
        parts["size"] = 4
    else:
        parts["size"] = 14 if mcap < 3e8 else 18 if mcap < 2e9 else 12 if mcap < 1e10 else 5 if mcap < 4e10 else 0 if mcap < 1.5e11 else -10
        if mcap < 3e8:
            risks.append("Microcap: zeer volatiel, vaak verwatering via aandelenuitgifte")

    px = cand.get("px") or {}
    r3 = px.get("r3m")
    if r3 is None:
        parts["priced"] = 0
    else:
        parts["priced"] = 12 if r3 < -0.10 else 10 if r3 < 0.15 else 3 if r3 < 0.40 else -6 if r3 < 0.80 else -15
        if r3 < 0.15:
            why.append(f"Koers nog niet opgelopen ({r3:+.0%} in 3m)")
        elif r3 >= 0.40:
            risks.append(f"Al {r3:+.0%} gestegen in 3 maanden: deels ingeprijsd")
    if (px.get("vol_ratio") or 0) >= 2.5:
        why.append(f"Volume {px['vol_ratio']:.1f}x hoger dan normaal: iemand positioneert zich")

    nw = cand.get("news") or {}
    if "n30" in nw:
        n = nw["n30"]
        parts["attention"] = 10 if n <= 5 else 6 if n <= 15 else 2 if n <= 40 else -4
        if n <= 15:
            why.append(f"Weinig media-aandacht ({n} headlines in 30d)")
        if nw.get("neg", 0) >= 2:
            parts["attention"] -= 6
            risks.append("Negatieve headlines (offering/onderzoek/vertraging)")
    else:
        parts["attention"] = 0

    ins = (cand.get("insiders") or {}).get("value", 0)
    parts["insiders"] = 10 if ins >= 100_000 else 5 if ins >= 25_000 else 0
    if ins >= 25_000:
        why.append(f"Insiders kochten ${ins / 1e3:,.0f}k op de beurs (90d)")

    hp = 0
    for e in (cand.get("holders") or {}).get("events", []):
        who = f"{e['name'][:40]} ({e['pct']:.1f}%)"
        if e["kind"] == "exit":
            hp -= 3 if e["specialist"] else 1
            risks.append(f"Grote belegger bouwt af: {who}")
        elif e["activist"] and e["kind"] in ("new", "up"):
            hp += 8
            why.append(f"Activist / strategisch belang (13D): {who}")
        elif e.get("passive") and e["kind"] in ("new", "up"):
            continue  # index funds buy mechanically: shown on the card, not scored
        elif e["kind"] in ("new", "up"):
            hp += 6 if e["specialist"] else 3
            why.append(f"{'Specialist/topbelegger' if e['specialist'] else 'Insider/oprichter' if e.get('individual') else 'Grote belegger'} "
                       f"{'stapt in' if e['kind'] == 'new' else 'bouwt bij'}: {who}")
    parts["holders"] = max(-5, min(10, hp))

    gp = 0
    for g in cand.get("gurus") or []:
        if g.get("score") is False:
            continue                    # shown on the card, not scored (e.g. Goldman Sachs: mostly client flows)
        q = f"Q{(int(g['period'][5:7]) - 1) // 3 + 1} {g['period'][:4]}"
        who = g["guru"].split(" (")[0]
        if g["pc"] == "Put":
            gp -= 3
            risks.append(f"{who} heeft putopties (inzet op daling) per {q}")
        elif g["change"] in ("new", "added"):
            gp += 6 if g["weight"] >= 0.01 else 3   # a 0.1% position is a toe in the water, not conviction
            why.append(f"{who}: {'nieuwe positie' if g['change'] == 'new' else 'bijgekocht'}"
                       f"{' (calls)' if g['pc'] == 'Call' else ''} in {q}, {g['weight']:.1%} van portefeuille")
        elif g["change"] == "held":
            gp += 3
            why.append(f"{who} houdt positie aan ({g['weight']:.1%} van portefeuille, {q})")
        else:
            gp -= 2
            risks.append(f"{who} {'verkocht alles' if g['change'] == 'sold' else 'bouwde af'} in {q}")
    if cand.get("gurus"):
        parts["gurus"] = max(-5, min(8, gp))

    oi = cand.get("oi")                 # market-wide insider buying (OpenInsider): clusters / CEO-CFO purchases
    if oi:
        boost = 12 if oi["strength"] >= 8 else 10 if oi["strength"] >= 5 else 6 if oi["strength"] >= 3 else 0
        if boost > parts["insiders"]:
            parts["insiders"] = boost
            who = "CEO" if oi.get("ceo") else "CFO" if oi.get("cfo") else f"{oi['insiders']} insiders"
            why.append(f"{'Cluster buy: ' if oi['insiders'] >= 2 else ''}{who} kocht(en) ${oi['value'] / 1e3:,.0f}k "
                       f"eigen aandelen ({oi['date']})")

    pol = cand.get("pol")               # US House members (STOCK Act)
    if pol:
        pp = min(6, 3 * len(pol["buyers"])) - min(4, 2 * len(pol["sellers"]))
        parts["politicians"] = pp
        if pol["buyers"]:
            why.append(f"Politici kochten: {', '.join(pol['buyers'][:3])}")
        if pol["sellers"]:
            risks.append(f"Politici verkochten: {', '.join(pol['sellers'][:3])}")

    fp, fwhy, frisk = fundamentals.points(cand.get("fund") or {})
    if cand.get("fund"):
        parts["fund"] = fp
        why += fwhy
        risks += frisk

    md = cand.get("media")              # contrarian: loud media attention = the public is already in
    if md and (md["n"] >= 5 or len(md["sources"]) >= 3):
        parts["hype"] = -4
        risks.append(f"Veel media-aandacht ({md['n']} vermeldingen in {', '.join(md['sources'][:3])}): publiek is al mee")

    if top["kind"] in BINARY:
        risks.append("Binair event: bij slecht nieuws kan de koers 30-70% dalen")
    total = max(0, min(100, round(sum(parts.values()))))
    tier = "Hot" if total >= 72 else "Radar" if total >= 55 else "Watch"
    return {"score": total, "tier": tier, "parts": {k: round(v, 1) for k, v in parts.items()}, "why": why, "risks": risks}


def prelim(cats: list[dict], today: date) -> float:
    pts = sorted((catalyst_points(c, today) for c in cats), reverse=True)
    return pts[0] + min(10, 4 * (len({c["kind"] for c in cats}) - 1))


def insider_score(c: dict) -> dict:
    """0-100 for a market-wide insider buy WITHOUT a catalyst: is this a stock worth researching now?

      insiders  - cluster size, money, CEO/CFO, % added to their stake (0-40)
      fund      - revenue growth/acceleration, profitability, dilution (x2: -16..+20)
      priced    - has not run up yet (-10..+10)
      size      - small/mid caps react most to insider conviction (-5..+10)
      smart     - politicians / scored 13F investors also buying (-5..+10)
      hype      - lots of media attention = late (-5..0)
    """
    oi, why, risks, parts = c["oi"], [], [], {}
    parts["insiders"] = oi["strength"] * 4
    who = []
    if oi.get("ceo"):
        who.append("CEO")
    if oi.get("cfo"):
        who.append("CFO")
    why.append(f"{oi['insiders']} insider{'s' if oi['insiders'] != 1 else ''}{' (' + '/'.join(who) + ')' if who else ''} "
               f"kocht(en) ${oi['value'] / 1e3:,.0f}k op de beurs · {oi['date']}"
               + (f" · belang +{oi['delta_own']:.0f}%" if oi["delta_own"] >= 5 else ""))
    fp, fwhy, frisk = fundamentals.points(c.get("fund") or {})
    parts["fund"] = fp * 2
    why += fwhy
    risks += frisk
    if not c.get("fund"):
        risks.append("Geen SEC-cijfers gevonden (buitenlands of nieuw bedrijf)")
    r3 = (c.get("px") or {}).get("r3m")
    if r3 is not None:
        parts["priced"] = 10 if r3 < -0.15 else 6 if r3 < 0.10 else 0 if r3 < 0.40 else -10
        if r3 >= 0.40:
            risks.append(f"Al {r3:+.0%} gestegen in 3 maanden")
        elif r3 < -0.15:
            why.append(f"Koers {r3:+.0%} in 3m: insiders kopen de dip")
    mcap = c.get("mcap")
    if mcap is not None:
        parts["size"] = 6 if mcap < 3e8 else 10 if mcap < 1e10 else 4 if mcap < 1e11 else -5
        if mcap < 3e8:
            risks.append("Microcap: weinig liquide en volatiel")
    smart = 0
    pol = c.get("pol")
    if pol and pol["buyers"]:
        smart += min(6, 3 * len(pol["buyers"]))
        why.append(f"Ook politici kochten: {', '.join(pol['buyers'][:3])}")
    for g in c.get("gurus") or []:
        if g.get("score") is False or g["pc"]:
            continue
        if g["change"] in ("new", "added"):
            smart += 4
            why.append(f"{g['guru'].split(' (')[0]}: {'nieuwe positie' if g['change'] == 'new' else 'bijgekocht'} (13F)")
        elif g["change"] in ("sold", "reduced"):
            smart -= 2
    parts["smart"] = max(-5, min(10, smart))
    md = c.get("media")
    if md and (md["n"] >= 5 or len(md["sources"]) >= 3):
        parts["hype"] = -5
        risks.append(f"Veel media-aandacht ({md['n']}x): publiek is al mee")
    total = max(0, min(100, round(sum(parts.values()) + 20)))   # +20 base: a real insider buy is itself a reason to look
    return {**c, "score": total, "parts": {k: round(v, 1) for k, v in parts.items()}, "why": why, "risks": risks,
            "tier": "Hot" if total >= 72 else "Radar" if total >= 55 else "Watch"}
