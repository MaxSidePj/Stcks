"""Catalyst Radar - finds companies heading into a share-price-moving event the market has not priced in yet.

Run:  python -m radar        (needs SEC_CONTACT_EMAIL; optional NTFY_TOPIC, DASHBOARD_URL, ANTHROPIC_API_KEY)
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import cache
from radar import (analysts, catalysts, dashboard, dates, fundamentals, gurus, insiders, llm, media, news, politicians, prices,
                   score, sec, track, trials)

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
STATE_FILE = ROOT / "state" / "radar.json"
TRACK_FILE = ROOT / "state" / "track.json"
ANALYST_FILE = ROOT / "state" / "analysts.json"
ANALYST_CSV = ROOT / "analyst_ratings.csv"

DEFAULTS = {
    "forms": "8-K,6-K",            # press releases of US (8-K) and foreign (6-K) SEC filers
    "lookback_days": 45,           # how far back to search fresh filings
    "pages_per_query": 2,          # x100 hits per full-text query
    "max_docs_per_run": 450,       # new documents to read per run (cached ones are free)
    "horizon_days": 450,           # ignore events further away than this
    "trials_back_days": 100,       # phase 3 trials whose primary completion passed recently ...
    "trials_ahead_days": 150,      # ... or is coming up soon
    "enrich_top": 45,              # candidates that get prices + news + insider checks
    "insider_top": 30,
    "alert_min_score": 65,
    "countdown_days": [14, 3],
    "max_mcap_alert": 5e10,        # no "new opportunity" pushes for companies above this size
    "llm_top": 12,                 # candidates Claude analyses (needs ANTHROPIC_API_KEY)
    "show_top": 60,
    "gurus": gurus.DEFAULT_GURUS,  # famous investors followed via their quarterly 13F: {"name": CIK}
    "insider_list_top": 40,        # market-wide insider buys that get prices + fundamentals (tab Insiders)
    "insider_alert_min": 80,       # push for an insider-buy conviction score from this level
    "politicians_days": 60,        # House trades filed in the last N days
    "politicians_max_pdfs": 120,   # PTR documents read per run (cached forever, so only new ones cost time)
    "politicians_follow": ["Pelosi"],  # push whenever one of these members files new trades
    "media_days": 14,
    "media": media.DEFAULT_FEEDS,  # {"name": RSS url}; YouTube: https://www.youtube.com/feeds/videos.xml?channel_id=UC...
    "track_max_prices": 400,       # price lookups per run for the track record
    **analysts.DEFAULTS,           # analyst ratings tracker (first tabs of the dashboard)
}


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    p = ROOT / "config.json"
    if p.exists():
        cfg.update(json.loads(p.read_text(encoding="utf-8")).get("radar", {}))
    return cfg


def load_watchlist() -> list[tuple[str, str]]:
    out = []
    p = ROOT / "companies.txt"
    for line in (p.read_text(encoding="utf-8").splitlines() if p.exists() else []):
        line = line.split("#", 1)[0].strip()
        if line:
            t, _, hint = line.partition("=")
            out.append((t.strip().upper(), hint.strip()))
    return out


def load_state() -> dict:
    s = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {}
    for k, v in (("alerted", {}), ("keys", {}), ("countdown", {}), ("alerts", []), ("scores", {}), ("guru_seen", {}),
                 ("pol_seen", []), ("oi_alerted", {}), ("pol_alerted", {})):
        s.setdefault(k, v)
    return s


def push(title: str, message: str, tags: list[str], priority: int = 3):
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        print(f"[push skipped - no NTFY_TOPIC] {title}\n{message}\n")
        return
    payload = {"topic": topic, "title": title, "message": message[:3800], "tags": tags, "priority": priority}
    if os.environ.get("DASHBOARD_URL"):
        payload["click"] = os.environ["DASHBOARD_URL"]
    req = urllib.request.Request("https://ntfy.sh/", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        urllib.request.urlopen(req, timeout=20).read()
    except Exception as e:
        print(f"  push failed: {e}")


ICON = {"analyst": "📈", "countdown": "⏰", "new": "🎯", "insider": "🧑‍💼", "politician": "🏛️"}


def cat_key(c: dict) -> str:
    w = c.get("window") or {}
    return f"{c['ticker']}|{c['kind']}|{w.get('start', '')[:7]}"


def insider_list(oi: dict, tmap: dict, guru_idx: dict, pol_idx: dict, med: dict, cfg: dict) -> list[dict]:
    """Insider buys scored on their own: insider strength + fundamentals + not run up yet + size + other smart money."""
    picks = sorted(oi.values(), key=lambda e: (-e["strength"], -e["value"]))[:cfg["insider_list_top"]]
    rows = []
    for e in picks:
        t = e["ticker"]
        co = tmap.get(t) or {}
        px = prices.stats(t)
        fund = fundamentals.get(co["cik"]) if co.get("cik") else {}
        shares = sec.shares_outstanding(co["cik"]) if co.get("cik") else None
        mcap = shares * px["price"] if shares and px.get("price") and px.get("currency") == "USD" else None
        rows.append(score.insider_score({"ticker": t, "name": co.get("name") or e["name"], "cik": co.get("cik"), "oi": e,
                                         "px": px, "fund": fund, "mcap": mcap, "gurus": guru_idx.get(t, []),
                                         "pol": pol_idx.get(t), "media": med["by_ticker"].get(t)}))
    return sorted(rows, key=lambda r: -r["score"])


def update_track(new_signals: list[tuple], today: date, cfg: dict) -> dict:
    data = track.load(TRACK_FILE)
    bench = prices.stats(track.BENCH).get("price")
    cache_px: dict[str, float] = {}

    def price(t):
        if t not in cache_px:
            cache_px[t] = prices.stats(t).get("price")
        return cache_px[t]
    for kind, t, p, sc, note in new_signals:
        if any(s["k"] == kind and s["t"] == t and (today - date.fromisoformat(s["d"])).days < track.DEDUPE_DAYS
               for s in data["signals"][-1500:]):
            continue
        track.record(data, kind, t, p or price(t), bench, today, sc, note)
    tickers = sorted(track.open_tickers(data, today))[:cfg["track_max_prices"]]
    track.update(data, {t: price(t) for t in tickers}, bench, today)
    track.save(TRACK_FILE, data)
    return data


def main():
    cfg = load_config()
    today = datetime.now(timezone.utc).date()
    now = datetime.now(timezone.utc).isoformat(timespec="minutes")
    state = load_state()
    errors: list[str] = []
    log = lambda m: (errors.append(m), print("  !", m, flush=True))  # noqa: E731
    SITE.mkdir(exist_ok=True)
    STATE_FILE.parent.mkdir(exist_ok=True)
    t0 = time.monotonic()

    tmap = sec.ticker_map()
    names = sec.name_index(tmap)
    long_names = {k: v for k, v in names.items() if len(k.split()) >= 2 and len(k) >= 10}

    # 1. scan sources ------------------------------------------------------------------
    print("SEC full-text scan ...", flush=True)
    found = catalysts.scan(cfg, today, log)
    print(f"  {len(found)} SEC catalysts", flush=True)
    print("ClinicalTrials.gov ...", flush=True)
    tr = trials.scan(cfg, today, names, log)
    print(f"  {len(tr)} trial readouts", flush=True)
    print("News scan ...", flush=True)
    nw = news.market_scan(today, tmap, long_names, log)
    print(f"  {len(nw)} news catalysts", flush=True)
    found += tr + nw
    print("13F famous investors ...", flush=True)
    guru_reports = gurus.load(cfg, names, log)
    guru_idx = gurus.by_ticker(guru_reports)
    print("Insider buying, market-wide (OpenInsider) ...", flush=True)
    oi = insiders.scan(log)
    print(f"  {len(oi)} companies with insider purchases", flush=True)
    print("Politicians (US House disclosures) ...", flush=True)
    pol_trades = politicians.scan(cfg, today, log)
    pol_idx = politicians.by_ticker([t for t in pol_trades if not t["option"]])
    print(f"  {len(pol_trades)} trades", flush=True)
    print("Media feeds (YouTube, podcasts, CNBC) ...", flush=True)
    med = media.scan(cfg, today, tmap, long_names, log)
    print(f"  {len(med['items'])} items mentioning stocks", flush=True)

    print("Analyst ratings (Google News, optional FMP/Finnhub, analyst_ratings.csv) ...", flush=True)
    try:
        ana = analysts.run(cfg, today, tmap, names, ANALYST_FILE, ANALYST_CSV, log)
    except Exception as ex:                      # never let this break the catalyst radar
        log(f"Analisten-tracker faalde: {ex}")
        ana = None

    watch = load_watchlist()
    watch_t = {t for t, _ in watch}
    for t, hint in watch:
        co = tmap.get(t) or tmap.get(t.replace(".", "-"))
        if co:
            try:
                found += catalysts.watchlist_scan(co["cik"], co["ticker"], co["name"], cfg, today)
            except Exception as ex:
                log(f"{t}: watchlist filing scan failed ({ex})")

    # 2. group per company -------------------------------------------------------------
    by_t: dict[str, list[dict]] = defaultdict(list)
    for c in found:
        by_t[c["ticker"]].append(c)
    cands = []
    for t, cs in by_t.items():
        cs = score.dedupe(cs)
        cands.append({"ticker": t, "cik": cs[0].get("cik"), "name": cs[0]["name"], "catalysts": cs,
                      "watch": t in watch_t, "pre": score.prelim(cs, today)})
    for t, hint in watch:                       # watchlist names without any catalyst still get a card
        if t not in by_t:
            co = tmap.get(t) or {}
            cands.append({"ticker": t, "cik": co.get("cik"), "name": co.get("name") or hint or t, "catalysts": [],
                          "watch": True, "pre": 0})
    cands.sort(key=lambda c: -c["pre"])
    print(f"{len(cands)} companies with catalysts", flush=True)

    # 3. enrich the most promising ----------------------------------------------------
    enrich = [c for c in cands[:cfg["enrich_top"]]] + \
        [c for c in cands[cfg["enrich_top"]:]
         if c["watch"] or (c["catalysts"] and (c["ticker"] in guru_idx or c["ticker"] in oi))]
    for i, c in enumerate(enrich):
        print(f"  enrich {c['ticker']}", flush=True)
        c["px"] = prices.stats(c["ticker"])
        shares = sec.shares_outstanding(c["cik"]) if c.get("cik") else None
        if shares and c["px"].get("price") and c["px"].get("currency") == "USD":
            c["mcap"] = shares * c["px"]["price"]
        c["news"] = news.company(c["name"], c["ticker"])
        c["gurus"] = guru_idx.get(c["ticker"], [])
        c["oi"], c["pol"] = oi.get(c["ticker"]), pol_idx.get(c["ticker"])
        c["media"] = med["by_ticker"].get(c["ticker"])
        if c.get("cik"):
            c["fund"] = fundamentals.get(c["cik"])
        if c.get("cik") and i < cfg["insider_top"]:
            c["insiders"] = sec.insider_buys(c["cik"])
            c["holders"] = sec.big_holders(c["cik"])
        keep = []
        for k in c["catalysts"]:
            hit = news.resolved(k["kind"], k.get("seen"), c["news"]["items"])
            if hit:
                c.setdefault("resolved", []).append({"kind": k["kind"], "title": hit["title"], "url": hit["url"]})
            else:
                keep.append(k)
        c["catalysts"] = keep

    ranked = []
    for c in enrich:
        if c["catalysts"]:
            c.update(score.score(c, today))
            ranked.append(c)
        elif c["watch"]:
            c.update({"score": 0, "tier": "Geen event", "why": [], "risks": [], "parts": {}})
            ranked.append(c)
    ranked.sort(key=lambda c: -c["score"])

    # 4. optional Claude thesis --------------------------------------------------------
    top_ai = [c for c in ranked if c["catalysts"]][:cfg["llm_top"]]
    llm.analyse(top_ai, log)
    for c in top_ai:
        ai = c.get("ai")
        if ai:
            c["score"] = max(0, min(100, c["score"] + (ai["overtuiging"] - 3) * 4 - (25 if ai["event_al_gebeurd"] else 0)))
            c["tier"] = "Hot" if c["score"] >= 72 else "Radar" if c["score"] >= 55 else "Watch"
    ranked.sort(key=lambda c: -c["score"])

    # 4b. insider-buying list (independent of catalysts) ------------------------------
    print("Insider list: prices + fundamentals ...", flush=True)
    insider_rows = insider_list(oi, tmap, guru_idx, pol_idx, med, cfg)

    # 5. alerts ------------------------------------------------------------------------
    first_run = not state.get("initialized")
    alerts = []

    new_signals: list[tuple] = []           # (kind, ticker, price or None, score, note) for the track record

    def alert(c, kind, title, body):
        alerts.append({"date": now, "ticker": c["ticker"], "kind": kind, "title": title, "body": body, "score": c["score"]})

    for c in ranked:
        if not c["catalysts"]:
            continue
        top = c["catalysts"][0]
        when = dates.label(top.get("window"))
        last = state["alerted"].get(c["ticker"])
        prev_score = state["scores"].get(c["ticker"], 0)
        small_enough = (c.get("mcap") or 0) <= cfg["max_mcap_alert"]
        if c["score"] >= cfg["alert_min_score"] and small_enough and (
                not last or (today - date.fromisoformat(last)).days > 21 or prev_score < cfg["alert_min_score"] - 10):
            alert(c, "new", f"{c['ticker']} {c['score']} · {catalysts.KINDS[top['kind']]}",
                  f"{when} · {c['name'][:30]}" + (f" · {c['ai']['thesis'][:160]}" if c.get("ai") else f" · {'; '.join(c['why'][1:3])}"))
            state["alerted"][c["ticker"]] = today.isoformat()
            new_signals.append(("catalyst", c["ticker"], (c.get("px") or {}).get("price"), c["score"],
                                catalysts.KINDS[top["kind"]].split(" (")[0]))
        for k in c["catalysts"]:
            key = cat_key(k)
            if c["watch"] and key not in state["keys"] and not first_run:
                alert(c, "watch", f"{c['ticker']} (watchlist): nieuwe catalyst", f"{catalysts.KINDS[k['kind']]} · {dates.label(k.get('window'))}")
            state["keys"][key] = state["keys"].get(key, today.isoformat())
            w = k.get("window")
            if w and w["exact"] and (c["score"] >= cfg["alert_min_score"] - 10 or c["watch"]):
                days = (date.fromisoformat(w["start"]) - today).days
                for d in sorted(cfg["countdown_days"]):
                    if 0 <= days <= d and f"{key}|{d}" not in state["countdown"]:
                        state["countdown"][f"{key}|{d}"] = today.isoformat()
                        alert(c, "countdown", f"⏰ {c['ticker']}: {catalysts.KINDS[k['kind']]} over {days} dagen",
                              f"{w['text']} · score {c['score']}")
                        break
        state["scores"][c["ticker"]] = c["score"]

    # insider buys: push the strongest new ones (max 3 per run)
    seeding = first_run or not state.get("signals_initialized")   # first run with these sources: no backlog pushes
    pushed = 0
    for r in insider_rows:
        if r["score"] >= 50 and r["oi"]["strength"] >= 5:
            new_signals.append(("insider", r["ticker"], r["px"].get("price"), r["score"], f"trade {r['oi']['date']}"))
        last = state["oi_alerted"].get(r["ticker"])
        if r["score"] >= cfg["insider_alert_min"] and (seeding or pushed < 3) and (
                not last or (today - date.fromisoformat(last)).days > 30):
            state["oi_alerted"][r["ticker"]] = today.isoformat()
            pushed += 1
            if not seeding:
                alerts.append({"date": now, "ticker": r["ticker"], "kind": "insider", "score": r["score"],
                               "title": f"{r['ticker']} {r['score']} · insiders kopen eigen aandelen",
                               "body": " · ".join(r["why"][:3])})

    # politicians: followed members (Pelosi ...) and several members buying the same stock
    seen_docs = set(state["pol_seen"])
    for doc in dict.fromkeys(t["doc"] for t in politicians.followed(pol_trades, cfg.get("politicians_follow") or [])):
        if doc in seen_docs:
            continue
        seen_docs.add(doc)
        txs = [x for x in pol_trades if x["doc"] == doc]
        body = "\n".join(f"{'koopt' if x['type'] == 'buy' else 'verkoopt'} {x['ticker']}{' (opties)' if x['option'] else ''} "
                         f"{x['amount']} op {x['traded']}" for x in txs[:8])
        if not seeding:                          # goes out with this run's alert push
            alerts.append({"date": now, "ticker": "", "kind": "politician", "score": 0,
                           "title": f"{txs[0]['member']}: nieuwe transacties (gemeld {txs[0]['filed']})",
                           "body": body.replace("\n", " · ")})
    state["pol_seen"] = sorted(seen_docs | {t["doc"] for t in pol_trades})[-800:]
    recent_cut = (today - timedelta(days=14)).isoformat()
    for tk, e in pol_idx.items():
        recent = sorted({x["member"] for x in pol_trades
                         if x["ticker"] == tk and x["type"] == "buy" and not x["option"] and x["filed"] >= recent_cut})
        if recent:
            new_signals.append(("politician", tk, None, None, ", ".join(recent)))
        last = state["pol_alerted"].get(tk)
        if len(e["buyers"]) >= 3 and (not last or (today - date.fromisoformat(last)).days > 30):
            state["pol_alerted"][tk] = today.isoformat()
            if not seeding:
                alerts.append({"date": now, "ticker": tk, "kind": "politician", "score": 0,
                               "title": f"🏛️ {tk}: {len(e['buyers'])} politici kochten",
                               "body": ", ".join(e["buyers"][:5])})

    # famous investors' fresh 13F and media buzz go into the track record too
    for r in guru_reports:
        if r.get("score", True) and (today - date.fromisoformat(r["filed"])).days <= 7:
            for p in r["positions"]:
                if p["ticker"] and not p["pc"] and p["change"] in ("new", "added") and p["weight"] >= 0.01:
                    new_signals.append(("guru", p["ticker"], None, None, f"{r['guru'].split(' (')[0]}: {p['change']}"))
    for tk, e in med["by_ticker"].items():
        if len(e["sources"]) >= 2:
            new_signals.append(("media", tk, None, None, ", ".join(e["sources"][:3])))

    print("Track record ...", flush=True)
    track_data = update_track(new_signals, today, cfg)

    cutoff = (today - timedelta(days=120)).isoformat()
    state["keys"] = {k: v for k, v in state["keys"].items() if v >= cutoff}
    state["countdown"] = {k: v for k, v in state["countdown"].items() if v >= cutoff}
    state["alerted"] = {k: v for k, v in state["alerted"].items() if v >= cutoff}
    state["scores"] = {c["ticker"]: c["score"] for c in ranked}

    if first_run:
        hot = [c for c in ranked if c["catalysts"]][:6]
        push("🎯 Catalyst Radar staat aan", f"{len(ranked)} bedrijven met een komend event. Top: " +
             ", ".join(f"{c['ticker']} {c['score']}" for c in hot), ["dart"], 3)
        alerts = [a for a in alerts if a["kind"] != "watch"]
    elif alerts:
        hot = any(a["score"] >= 72 for a in alerts)
        lines = [f"{ICON.get(a['kind'], '👀')} {a['title']}\n   {a['body']}" for a in alerts[:8]]
        push(f"Catalyst Radar · {len(alerts)} alert{'s' if len(alerts) > 1 else ''}", "\n".join(lines),
             ["dart"], 4 if hot else 3)
    if not first_run and state.get("summary_date") != today.isoformat():
        state["summary_date"] = today.isoformat()
        top = [c for c in ranked if c["catalysts"]][:5]
        push("Catalyst Radar · dagoverzicht", "\n".join(
            f"{c['ticker']} {c['score']} · {catalysts.KINDS[c['catalysts'][0]['kind']].split(' (')[0]} · {dates.label(c['catalysts'][0].get('window'))}"
            for c in top), ["newspaper"], 2)

    early = (ana or {}).get("early") or {}
    if ana and (early.get("top") or early.get("clusters")) and cfg.get("analyst_push_top", True):
        lines = [f"🚀 {c['t']}: {c['n']} top-analisten positief"
                 + (f" (gem. upside {c['up'] * 100:+.0f}%)" if c.get("up") is not None else "")
                 + " · " + ", ".join(c["a"][:3]) for c in early.get("clusters", [])[:5]]
        lines += analysts.push_lines(early.get("top", []))
        push(f"🚀 Vroege koopsignalen · {len(early.get('clusters', []))} clusters, {len(early.get('top', []))} top-calls",
             "\n".join(lines[:10]), ["rocket"], 4)
        for c in early.get("clusters", [])[:10]:
            alerts.append({"date": now, "ticker": c["t"], "kind": "analyst", "score": 0,
                           "title": f"🚀 {c['t']}: {c['n']} top-analisten positief", "body": ", ".join(c["a"])})

    if ana and ana["fresh"] and cfg.get("analyst_push", True):
        lines = analysts.push_lines(ana["fresh"])
        push(f"📈 Analisten · {len(ana['fresh'])} nieuwe rating{'s' if len(ana['fresh']) > 1 else ''}",
             "\n".join(lines), ["chart_with_upwards_trend"], 3)
        for x in ana["fresh"][:20]:
            alerts.append({"date": now, "ticker": x["t"], "kind": "analyst", "score": 0,
                           "title": f"{x['a']} ({x['f']}): {x['t']} {analysts.LABEL.get(x.get('r') or x.get('code') or '', '')}",
                           "body": (x.get("h") or "")[:160]})

    for r in guru_reports:                      # a famous investor published a new quarterly 13F
        if state["guru_seen"].get(str(r["cik"])) != r["accn"]:
            newly_added = str(r["cik"]) not in state["guru_seen"] and state["guru_seen"]
            state["guru_seen"][str(r["cik"])] = r["accn"]
            if newly_added or not r.get("score", True):
                continue        # investor just added to config (old 13F) or display-only (Goldman): no push
            on_radar = [p["ticker"] for p in r["positions"] if p["ticker"] in state["scores"] and p["change"] in ("new", "added")]
            body = gurus.summary(r) + (f"\n🎯 Ook op de radar: {', '.join(on_radar)}" if on_radar else "")
            push(f"💼 {r['guru']}: nieuwe 13F", body, ["briefcase"], 4)
            alerts.append({"date": now, "ticker": "", "kind": "guru", "title": f"{r['guru']}: nieuwe 13F ({r['period']})",
                           "body": body.replace("\n", " · "), "score": 0})

    state["alerts"] = (list(reversed(alerts)) + state["alerts"])[:300]
    state["initialized"] = True
    state["signals_initialized"] = True
    state["last_run"] = now

    # 6. dashboard ---------------------------------------------------------------------
    stats = {"sec": sum(1 for c in found if c["source"].startswith("SEC")), "trials": len(tr), "news": len(nw),
             "companies": len(cands), "seconds": round(time.monotonic() - t0), "ai": llm.available()}
    shown = ranked[:cfg["show_top"]] + [c for c in ranked[cfg["show_top"]:] if c["watch"]]
    extra = {"insiders": insider_rows, "politicians": pol_trades, "media": med,
             "track": {"summary": track.summary(track_data), "signals": track_data["signals"][-300:]},
             "analysts": ana}
    (SITE / "index.html").write_text(dashboard.render(shown, state["alerts"], stats, errors, now, cfg, guru_reports, extra),
                                     encoding="utf-8")
    STATE_FILE.write_text(json.dumps(state, separators=(",", ":")), encoding="utf-8")
    cache.prune(max_age_days=35)
    print(f"\nDone in {stats['seconds']}s: {len(ranked)} ranked, {sum(c['tier'] == 'Hot' for c in ranked)} hot, "
          f"{len(alerts)} alerts, {len(errors)} warnings.")


if __name__ == "__main__":
    main()
