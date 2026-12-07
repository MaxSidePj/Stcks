"""Single-file mobile dashboard (data embedded as JSON, rendered client-side)."""
from __future__ import annotations

import json
from datetime import date

from radar import dates
from radar.catalysts import KINDS

GROUP = {"fda": "FDA", "adcom": "FDA", "designation": "FDA", "readout": "Studie", "trial": "Studie",
         "ma": "M&A", "eu": "EU", "news": "Nieuws"}


def _row(c: dict) -> dict:
    px = c.get("px") or {}
    return {
        "t": c["ticker"], "n": c["name"], "s": c["score"], "tier": c["tier"], "w": c["watch"],
        "mcap": c.get("mcap"), "r1": px.get("r1m"), "r3": px.get("r3m"), "fh": px.get("from_high"),
        "vr": px.get("vol_ratio"), "p": px.get("price"), "cur": px.get("currency"), "sp": px.get("spark") or [],
        "n30": (c.get("news") or {}).get("n30"), "nl": (c.get("news") or {}).get("link"),
        "hl": [{"t": i["title"], "u": i["url"], "d": i["date"]} for i in (c.get("news") or {}).get("items", [])[:6]],
        "ins": (c.get("insiders") or {}).get("value") or 0,
        "hold": (c.get("holders") or {}).get("events", []),
        "gu": c.get("gurus") or [],
        "why": c.get("why", []), "risk": c.get("risks", []), "ai": c.get("ai"), "parts": c.get("parts", {}),
        "res": c.get("resolved", []),
        "c": [{"k": k["kind"], "g": GROUP[k["kind"]], "l": KINDS[k["kind"]], "wl": dates.label(k.get("window")),
               "a": (k.get("window") or {}).get("start"), "b": (k.get("window") or {}).get("end"),
               "wt": (k.get("window") or {}).get("text"), "e": k["evidence"], "src": k["source"], "u": k["url"],
               "seen": k.get("seen")} for k in c["catalysts"][:8]],
        "cik": c.get("cik"),
        "fu": _fund(c.get("fund")),
        "pol": c.get("pol"), "md": c.get("media"),
    }


def _fund(f: dict | None) -> dict | None:
    if not f:
        return None
    keys = ("last_q", "rev_yoy", "rev_yoy_prev", "rev_fy_growth", "margin", "margin_prev", "fcf_margin", "dilution",
            "turned_profitable", "rev_quarters", "rev_years")
    return {k: f.get(k) for k in keys if f.get(k) is not None}


def _ins(r: dict) -> dict:
    px = r.get("px") or {}
    return {"t": r["ticker"], "n": r["name"], "s": r["score"], "tier": r["tier"], "mcap": r.get("mcap"),
            "r3": px.get("r3m"), "r1": px.get("r1m"), "p": px.get("price"), "sp": px.get("spark") or [],
            "oi": r["oi"], "fu": _fund(r.get("fund")), "why": r["why"], "risk": r["risks"], "parts": r["parts"],
            "cik": r.get("cik"), "md": r.get("media"), "pol": r.get("pol")}


def _guru(r: dict) -> dict:
    pos = [p for p in r["positions"] if p["change"] != "held" or p["weight"] >= 0.01][:120]
    return {"g": r["guru"], "per": r["period"], "prev": r["prev_period"], "filed": r["filed"], "tot": r["total"],
            "n": sum(1 for p in r["positions"] if p["value"]),
            "url": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={r['cik']}&type=13F-HR",
            "p": [{"t": p["ticker"], "n": p["name"], "pc": p["pc"], "v": p["value"] or p.get("old_value", 0),
                   "w": p["weight"], "ch": p["change"], "cp": p["chg_pct"]} for p in pos]}


def _ana(a: dict | None) -> dict | None:
    """Analyst tracker payload, slimmed: headline text only for the newest ratings, empty fields dropped."""
    if not a:
        return None
    feed = []
    for i, r in enumerate(a.get("feed") or []):
        row = {k: v for k, v in r.items() if v not in (None, "") and k != "done"}
        if i >= 1500:
            row.pop("h", None)
        feed.append(row)
    return {"leaders": a.get("leaders") or [], "feed": feed, "px": a.get("px") or {}, "names": a.get("names") or {},
            "info": a.get("info") or {}, "last": a.get("last") or {}, "seen": a.get("seen") or []}


def render(cands, alerts, stats, errors, generated, cfg, guru_reports=(), extra=None) -> str:
    extra = extra or {}
    med = extra.get("media") or {}
    pol = sorted(extra.get("politicians") or [], key=lambda t: (t["filed"], t["traded"]), reverse=True)
    data = {"rows": [_row(c) for c in cands], "gurus": [_guru(r) for r in guru_reports], "alerts": alerts[:150], "stats": stats, "errors": errors[:15],
            "generated": generated, "today": date.today().isoformat(), "alertMin": cfg["alert_min_score"],
            "ins": [_ins(r) for r in extra.get("insiders") or []],
            "pol": [{k: t[k] for k in ("member", "district", "ticker", "asset", "type", "partial", "option", "owner",
                                       "traded", "filed", "amount", "mid", "url")} for t in pol[:400]],
            "follow": cfg.get("politicians_follow") or [],
            "med": {"items": (med.get("items") or [])[:120], "by": med.get("by_ticker") or {}, "feeds": med.get("feeds") or []},
            "track": extra.get("track") or {"summary": [], "signals": []},
            "ana": _ana(extra.get("analysts"))}
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str).replace("</", "<\\/")
    return HTML.replace("__DATA__", blob)


HTML = r"""<!doctype html>
<html lang="nl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0b0f17"><title>Stcks · Analisten & Catalyst Radar</title>
<style>
:root{--bg:#0b0f17;--card:#131a26;--line:#223047;--tx:#e6edf6;--mu:#8b9bb3;--hot:#ff5d5d;--rad:#ffb020;--wat:#4ea1ff;--pos:#2ecc8f;--neg:#ff6b6b}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:15px/1.45 -apple-system,Segoe UI,Roboto,sans-serif}
header{position:sticky;top:0;z-index:5;background:rgba(11,15,23,.94);backdrop-filter:blur(8px);border-bottom:1px solid var(--line);padding:12px 14px 8px}
h1{font-size:19px;margin:0}h1 span{color:var(--mu);font-weight:400;font-size:13px;margin-left:6px}
nav{display:flex;gap:6px;margin-top:10px;overflow-x:auto}nav button,.chip{background:#1a2333;border:1px solid var(--line);color:var(--tx);border-radius:16px;padding:5px 12px;font-size:13px;white-space:nowrap;cursor:pointer}
nav button.on,.chip.on{background:#2b3c5c;border-color:#4a6491}
.filters{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}.filters input{flex:1;min-width:140px;background:#0f1520;border:1px solid var(--line);color:var(--tx);border-radius:8px;padding:6px 10px}
main{padding:12px;max-width:900px;margin:0 auto}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 14px;margin-bottom:12px}
.top{display:flex;align-items:center;gap:10px}.sc{min-width:46px;height:46px;border-radius:12px;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:18px}
.Hot{background:rgba(46,204,143,.18);color:var(--pos)}.Radar{background:rgba(255,176,32,.15);color:var(--rad)}.Watch,.Geen{background:rgba(78,161,255,.13);color:var(--wat)}
.tk{font-weight:700;font-size:17px}.nm{color:var(--mu);font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ev{margin-top:8px;font-weight:600}.ev small{font-weight:400;color:var(--mu)}
.cd{display:inline-block;margin-left:6px;padding:1px 8px;border-radius:10px;background:#24324a;font-size:12px;font-weight:600}
.meta{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}.meta span{background:#0f1520;border:1px solid var(--line);border-radius:8px;padding:2px 8px;font-size:12px;color:var(--mu)}
.meta b{color:var(--tx);font-weight:600}.pos{color:var(--pos)!important}.neg{color:var(--neg)!important}
ul{margin:8px 0 0;padding-left:18px}li{margin:2px 0}.risk li{color:#ffc78a}
.ai{margin-top:10px;background:#101a2b;border-left:3px solid #7c5cff;padding:8px 10px;border-radius:6px;font-size:14px}.ai b{color:#b9a8ff}
details{margin-top:8px}summary{cursor:pointer;color:var(--wat);font-size:13px}
.cat{border-top:1px dashed var(--line);padding:8px 0;font-size:13px}.cat q{display:block;color:#c5d1e3;margin:4px 0;font-style:italic}
a{color:var(--wat);text-decoration:none}.src{color:var(--mu)}
.badge{font-size:11px;padding:1px 7px;border-radius:8px;background:#2a2140;color:#c8b6ff;margin-left:6px}
.month{color:var(--mu);font-size:13px;margin:16px 0 6px;text-transform:uppercase;letter-spacing:.05em}
.row{display:flex;gap:10px;align-items:baseline;padding:8px 10px;background:var(--card);border:1px solid var(--line);border-radius:10px;margin-bottom:6px;cursor:pointer}
.row .d{min-width:92px;color:var(--mu);font-size:12px}.row .x{flex:1}
.empty{color:var(--mu);text-align:center;padding:40px}.foot{color:var(--mu);font-size:12px;margin:20px 0}
.al{padding:8px 10px;border-bottom:1px solid var(--line)}.al .d{color:var(--mu);font-size:12px}
svg{vertical-align:middle}
nav#sub{margin-top:6px;padding-top:6px;border-top:1px dashed var(--line)}nav#sub button{font-size:12px;padding:4px 10px}
.lb{display:flex;align-items:center;gap:10px;padding:10px 12px;background:var(--card);border:1px solid var(--line);border-radius:12px;margin-bottom:6px;cursor:pointer}
.lb:hover{border-color:#4a6491}.lb .rk{color:var(--mu);font-size:12px;min-width:22px;text-align:right}.lb .x{flex:1;min-width:0}
.lb .sc{min-width:42px;height:42px;font-size:16px}.hr{height:6px;border-radius:3px;background:#0f1520;margin-top:5px;overflow:hidden;max-width:220px}.hr i{display:block;height:100%;background:#2ecc8f;border-radius:3px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:8px;margin-top:10px}
.tile{background:#0f1520;border:1px solid var(--line);border-radius:10px;padding:8px 10px}.tile b{display:block;font-size:20px}.tile span{color:var(--mu);font-size:12px}
.rt{display:inline-block;padding:1px 8px;border-radius:8px;font-size:12px;font-weight:600;background:#0f1520;border:1px solid var(--line)}
.rt.B,.rt.SB{color:var(--pos);border-color:#1f5a43}.rt.S,.rt.SS{color:var(--neg);border-color:#6a2a2a}.rt.H{color:var(--mu)}
.rt.SB{background:#2ecc8f;color:#0b0f17;border-color:#2ecc8f}.rt.SS{background:#ff6b6b;color:#0b0f17;border-color:#ff6b6b}
.star{cursor:pointer;color:var(--mu);font-size:18px;padding:0 2px;user-select:none}.star.on{color:#ffcf40}.star:hover{color:#ffcf40}
.lbx{display:inline-block;font-size:11px;padding:0 6px;border-radius:7px;background:#0f1520;border:1px solid var(--line);color:var(--mu);margin-left:4px}
.strongrow td{background:rgba(255,207,64,.05)}.strongrow td:first-child{box-shadow:inset 3px 0 0 #ffcf40}
.lbx span+span{margin-left:10px}.spk{flex:none}@media(max-width:520px){.spk{display:none}}.tile.pft{border-color:#1f4a6a}.tile.strongt{border-color:#6a5a1f}.tile.strongt b{color:#ffcf40}.tile.ptt{border-color:#6a4f1a}.tile.ptt b{color:#ffb020}
.mix{display:flex;gap:2px;height:10px;margin-top:8px;max-width:420px}.mix i{display:block;height:100%;border-radius:3px}
table.t{width:100%;border-collapse:collapse;font-size:13px;margin-top:8px}table.t th{color:var(--mu);text-align:left;font-weight:400;padding:4px}table.t td{border-top:1px solid var(--line);padding:5px 4px;vertical-align:top}
#tip{position:fixed;z-index:20;display:none;pointer-events:none;background:#0f1520;border:1px solid #4a6491;border-radius:8px;padding:6px 9px;font-size:12px;max-width:280px;box-shadow:0 4px 18px rgba(0,0,0,.4)}
.chart{width:100%;height:auto;display:block;margin-top:6px;touch-action:pan-y}
.back{display:inline-block;margin-bottom:8px;cursor:pointer;color:var(--wat)}
</style></head><body>
<header><h1>📈 Stcks<span id="gen"></span></h1>
<nav id="tabs"><button data-t="ana" class="on">🏆 Analisten</button><button data-t="kans">🚀 Kansen</button><button data-t="rat">📋 Ratings</button><button data-t="stk">📊 Aandelen</button><button data-t="pin">⭐ Mijn lijst</button><button data-t="more">🎯 Radar &amp; meer ▸</button></nav>
<nav id="sub" style="display:none"><button data-s="radar" class="on">Radar</button><button data-s="cal">Kalender</button><button data-s="alerts">Alerts</button><button data-s="watch">Watchlist</button><button data-s="ins">Insiders</button><button data-s="pol">Politici</button><button data-s="gurus">Beleggers</button><button data-s="med">Media</button><button data-s="res">Resultaten</button><button data-s="info">Uitleg</button></nav>
<div class="filters" id="flt"><input id="q" placeholder="Zoek ticker, naam, ziekte…">
<span class="chip" data-g="FDA">FDA</span><span class="chip" data-g="Studie">Studies</span><span class="chip" data-g="M&A">M&amp;A</span><span class="chip" data-g="EU">EU</span>
<span class="chip" data-f="small">&lt; $2B</span><span class="chip" data-f="soon">≤ 90 dagen</span><span class="chip" data-f="cool">Nog niet gestegen</span></div>
</header><main id="out"></main>
<script>
const D=__DATA__;
const $=s=>document.querySelector(s), today=new Date(D.today);
let tab="ana", sub="radar", groups=new Set(), flags=new Set();
const pct=v=>v==null?"–":(v>0?"+":"")+(v*100).toFixed(0)+"%";
const cls=v=>v==null?"":v>=0?"pos":"neg";
const money=v=>v==null?"?":v>=1e9?"$"+(v/1e9).toFixed(1)+"B":"$"+(v/1e6).toFixed(0)+"M";
const days=a=>a?Math.round((new Date(a)-today)/864e5):null;
const esc=s=>String(s??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
function spark(v){if(v.length<5)return"";const w=110,h=28,mn=Math.min(...v),mx=Math.max(...v),r=mx-mn||1;
 const p=v.map((x,i)=>(i*w/(v.length-1)).toFixed(1)+","+(h-(x-mn)/r*h).toFixed(1)).join(" ");
 const up=v[v.length-1]>=v[0];return `<svg width="${w}" height="${h}"><polyline fill="none" stroke="${up?"#2ecc8f":"#ff6b6b"}" stroke-width="1.6" points="${p}"/></svg>`}
function cd(c){const d=days(c.a);if(d==null)return"";if(d<=0)return`<span class="cd">nu (venster loopt)</span>`;return`<span class="cd">over ${d} d</span>`}
function match(r){
 const q=$("#q").value.trim().toLowerCase();
 if(q&&!(r.t.toLowerCase().includes(q)||r.n.toLowerCase().includes(q)||r.c.some(c=>c.e.toLowerCase().includes(q))))return false;
 if(groups.size&&!r.c.some(c=>groups.has(c.g)))return false;
 if(flags.has("small")&&!(r.mcap&&r.mcap<2e9))return false;
 if(flags.has("soon")&&!r.c.some(c=>{const d=days(c.a);return d!=null&&d<=90}))return false;
 if(flags.has("cool")&&!(r.r3!=null&&r.r3<0.15))return false;
 return true}
function card(r){
 const c0=r.c[0];
 const ev=c0?`<div class="ev">${esc(c0.l)} · ${esc(c0.wl)} ${cd(c0)}<br><small>${esc(c0.wt||"")}</small></div>`:`<div class="ev"><small>Geen catalyst gevonden in filings, studies of nieuws.</small></div>`;
 const ai=r.ai?`<div class="ai"><b>Claude:</b> ${esc(r.ai.thesis)}<br><b>Upside:</b> ${esc(r.ai.upside)}<br><b>Risico:</b> ${esc(r.ai.grootste_risico)}<br><b>Ingeprijsd:</b> ${esc(r.ai.ingeprijsd)} · <b>Overtuiging:</b> ${"●".repeat(r.ai.overtuiging)}${"○".repeat(5-r.ai.overtuiging)}${r.ai.event_al_gebeurd?" · ⚠ event lijkt al gebeurd":""}</div>`:"";
 const cats=r.c.map(c=>`<div class="cat"><b>${esc(c.l)}</b> · ${esc(c.wl)} ${cd(c)}<q>“${esc(c.e)}”</q><a href="${esc(c.u)}" target="_blank">${esc(c.src)}</a> <span class="src">· gezien ${esc(c.seen||"")}</span></div>`).join("");
 const hl=r.hl.map(h=>`<li><a href="${esc(h.u)}" target="_blank">${esc(h.t)}</a> <span class="src">${esc(h.d)}</span></li>`).join("");
 const res=r.res.map(x=>`<li>Al gebeurd? <a href="${esc(x.url)}" target="_blank">${esc(x.title)}</a></li>`).join("");
 const parts=Object.entries(r.parts).map(([k,v])=>`${k} ${v>0?"+":""}${v}`).join(" · ");
 return `<div class="card"><div class="top"><div class="sc ${r.tier.split(" ")[0]}">${r.s||"–"}</div><div style="min-width:0;flex:1"><div class="tk">${esc(r.t)}${r.w?'<span class="badge">watchlist</span>':""}</div><div class="nm">${esc(r.n)}</div></div>${spark(r.sp)}</div>
 ${ev}
 <div class="meta"><span>mcap <b>${money(r.mcap)}</b></span><span>1m <b class="${cls(r.r1)}">${pct(r.r1)}</b></span><span>3m <b class="${cls(r.r3)}">${pct(r.r3)}</b></span><span>van top <b>${pct(r.fh)}</b></span>${r.vr?`<span>volume <b>${r.vr.toFixed(1)}x</b></span>`:""}<span>nieuws 30d <b>${r.n30??"–"}</b></span>${r.hold.some(h=>h.kind!=="exit"&&!h.passive)?`<span>grote beleggers <b class="pos">${r.hold.filter(h=>h.kind!=="exit"&&!h.passive).length}</b></span>`:""}${r.gu.map(g=>`<span>${esc(g.guru.split(" (")[0].split(" ").pop())} <b class="${g.pc==="Put"||g.change==="sold"||g.change==="reduced"?"neg":"pos"}">${g.pc==="Put"?"puts":g.change==="new"?"nieuw":g.change==="added"?"bijgekocht":g.change==="held"?"houdt":g.change==="sold"?"verkocht":"afgebouwd"}</b></span>`).join("")}${r.ins?`<span>insiders <b class="pos">$${(r.ins/1e3).toFixed(0)}k</b></span>`:""}${extraChips(r)}</div>
 ${r.why.length?`<ul>${r.why.map(w=>`<li>${esc(w)}</li>`).join("")}</ul>`:""}
 ${r.risk.length?`<ul class="risk">${r.risk.map(w=>`<li>${esc(w)}</li>`).join("")}</ul>`:""}
 ${ai}
 <details><summary>Bewijs (${r.c.length}) · cijfers · headlines · score-opbouw</summary>${fundBlock(r.fu)}${cats}${res?`<ul class="risk">${res}</ul>`:""}${r.hold.length?`<div class="cat"><b>Grote aandeelhouders (≥5%, 120d)</b><ul>${r.hold.map(h=>`<li class="${h.kind==="exit"?"neg":""}">${esc(h.name)} · ${h.pct}%${h.delta!=null?` (${h.delta>0?"+":""}${h.delta})`:""} · ${h.activist?"13D activist":h.individual?"persoon":"13G"}${h.specialist?" · biotech-specialist":""}${h.passive?" · indexfonds":""} · ${esc(h.date)}</li>`).join("")}</ul></div>`:""}${hl?`<ul>${hl}</ul>`:""}
 <div class="src" style="margin-top:6px">Score: ${esc(parts)}</div>
 <div style="margin-top:6px"><a href="https://finance.yahoo.com/quote/${esc(r.t)}" target="_blank">Koers</a> · ${r.nl?`<a href="${esc(r.nl)}" target="_blank">Nieuws</a> · `:""}${r.cik?`<a href="https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${r.cik}&type=&dateb=&owner=include&count=40" target="_blank">SEC-filings</a>`:""}</div></details></div>`}
function extraChips(r){let h="";const f=r.fu;
 if(f&&f.rev_yoy!=null)h+=`<span>omzet j/j <b class="${cls(f.rev_yoy)}">${pct(f.rev_yoy)}</b></span>`;
 if(f&&f.margin!=null)h+=`<span>marge <b class="${cls(f.margin)}">${pct(f.margin)}</b></span>`;
 if(r.pol&&r.pol.buyers&&r.pol.buyers.length)h+=`<span>politici <b class="pos">${r.pol.buyers.length} kopen</b></span>`;
 if(r.md&&r.md.n)h+=`<span>media <b class="${r.md.n>=5?"neg":""}">${r.md.n}x</b></span>`;
 return h}
function fundBlock(f){if(!f)return"";const q=f.rev_quarters||[];const mx=Math.max(...q.map(x=>Math.abs(x.v)),1);
 const bars=q.map(x=>`<div title="${esc(x.q)}: ${money(x.v)}" style="flex:1;display:flex;flex-direction:column;justify-content:flex-end;height:46px"><div style="height:${Math.max(2,Math.abs(x.v)/mx*46)}px;background:${x.v>=0?"#2b6cb0":"#c05656"};border-radius:2px"></div></div>`).join("");
 const yrs=(f.rev_years||[]).map(y=>`${y.y}: ${money(y.v)}`).join(" · ");
 return `<div class="cat"><b>Cijfers (SEC, t/m ${esc(f.last_q||"")})</b>
 <div class="meta">${f.rev_yoy!=null?`<span>omzet j/j <b class="${cls(f.rev_yoy)}">${pct(f.rev_yoy)}</b> (vorig kw ${pct(f.rev_yoy_prev)})</span>`:""}${f.rev_fy_growth!=null?`<span>omzet boekjaar <b class="${cls(f.rev_fy_growth)}">${pct(f.rev_fy_growth)}</b></span>`:""}${f.margin!=null?`<span>nettomarge <b>${pct(f.margin)}</b>${f.margin_prev!=null?` (was ${pct(f.margin_prev)})`:""}</span>`:""}${f.fcf_margin!=null?`<span>FCF-marge <b class="${cls(f.fcf_margin)}">${pct(f.fcf_margin)}</b></span>`:""}${f.dilution!=null?`<span>aandelen j/j <b class="${f.dilution>0.05?"neg":""}">${pct(f.dilution)}</b></span>`:""}</div>
 ${q.length?`<div style="display:flex;gap:3px;align-items:flex-end;margin-top:8px;max-width:360px">${bars}</div><div class="src">omzet per kwartaal (laatste ${q.length})</div>`:""}
 ${yrs?`<div class="src">Jaaromzet: ${esc(yrs)}</div>`:""}</div>`}
function insCard(r){const o=r.oi;
 return `<div class="card"><div class="top"><div class="sc ${r.tier}">${r.s}</div><div style="min-width:0;flex:1"><div class="tk">${esc(r.t)}${o.cluster?'<span class="badge">cluster</span>':""}${o.ceo?'<span class="badge">CEO</span>':""}${o.cfo?'<span class="badge">CFO</span>':""}</div><div class="nm">${esc(r.n)} · ${esc(o.industry||"")}</div></div>${spark(r.sp)}</div>
 <div class="meta"><span>insiders <b class="pos">${o.insiders}</b></span><span>bedrag <b class="pos">${money(o.value)}</b></span><span>laatste aankoop <b>${esc(o.date)}</b></span><span>mcap <b>${money(r.mcap)}</b></span><span>1m <b class="${cls(r.r1)}">${pct(r.r1)}</b></span><span>3m <b class="${cls(r.r3)}">${pct(r.r3)}</b></span>${extraChips(r)}</div>
 ${r.why.length?`<ul>${r.why.map(w=>`<li>${esc(w)}</li>`).join("")}</ul>`:""}${r.risk.length?`<ul class="risk">${r.risk.map(w=>`<li>${esc(w)}</li>`).join("")}</ul>`:""}
 <details><summary>Cijfers · kopers · score-opbouw</summary>${fundBlock(r.fu)}${o.people.length?`<div class="cat"><b>CEO/CFO-aankopen</b><ul>${o.people.map((p,i)=>`<li>${esc(p)} · ${esc(o.titles[i]||"")}</li>`).join("")}</ul></div>`:""}
 <div class="src" style="margin-top:6px">Score: ${esc(Object.entries(r.parts).map(([k,v])=>`${k} ${v>0?"+":""}${v}`).join(" · "))} · basis +20</div>
 <div style="margin-top:6px"><a href="${esc(o.url)}" target="_blank">OpenInsider</a> · <a href="https://finance.yahoo.com/quote/${esc(r.t)}" target="_blank">Koers</a>${r.cik?` · <a href="https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${r.cik}&type=4&owner=include&count=40" target="_blank">Form 4 (SEC)</a>`:""}</div></details></div>`}
function ins(){return (D.ins.length?D.ins.map(insCard).join(""):`<div class="empty">Geen insider-aankopen gevonden deze run.</div>`)+
 `<div class="src">Insiders (bestuurders, CEO, CFO) die met eigen geld op de beurs kopen. Clusters (meerdere insiders tegelijk) en CEO/CFO-aankopen zijn volgens onderzoek de sterkste insider-signalen. Bron: OpenInsider / SEC Form 4. Verkopen worden genegeerd: insiders verkopen om veel redenen, kopen maar om één.</div>`}
function pol(){if(!D.pol.length)return`<div class="empty">Geen recente transacties van politici.</div>`;
 const agg={};D.pol.filter(t=>t.type==="buy"&&!t.option).forEach(t=>{(agg[t.ticker]=agg[t.ticker]||new Set()).add(t.member)});
 const top=Object.entries(agg).sort((a,b)=>b[1].size-a[1].size).slice(0,15);
 const fol=D.follow.map(x=>x.toLowerCase());
 return `<div class="card"><b>Meest gekocht door politici</b><div class="meta">${top.map(([t,s])=>`<span><b>${esc(t)}</b> ${s.size} ${s.size>1?"leden":"lid"}</span>`).join("")}</div></div>
 <div class="card">${D.pol.slice(0,250).map(t=>`<div class="al"><div class="d">gemeld ${esc(t.filed)} · handel ${esc(t.traded)}${t.owner!=="self"?` · ${t.owner==="SP"?"partner":t.owner==="JT"?"gezamenlijk":"kind"}`:""}</div>
 <b class="${t.type==="buy"?"pos":"neg"}">${t.type==="buy"?"KOOP":t.type==="sell"?(t.partial?"VERKOOP (deels)":"VERKOOP"):"RUIL"}</b> <b>${esc(t.ticker)}</b>${t.option?' <span class="badge">opties</span>':""} · ${esc(t.amount)}<br>
 <span class="${fol.some(f=>t.member.toLowerCase().includes(f))?"pos":""}">${esc(t.member)}</span> <span class="src">(${esc(t.district)}) · ${esc(t.asset)}</span> · <a href="${esc(t.url)}" target="_blank">PDF</a></div>`).join("")}</div>
 <div class="src">Bron: officiële meldingen van het Amerikaanse Huis van Afgevaardigden (STOCK Act). Leden mogen tot 45 dagen na de transactie melden en bedragen zijn ranges: dit is een vertraagd signaal. Senaat: niet beschikbaar (blokkeert automatische toegang). Pushmelding bij nieuwe transacties van: ${esc(D.follow.join(", ")||"–")} (config.json → politicians_follow).</div>`}
function med(){const by=Object.entries(D.med.by).sort((a,b)=>b[1].sources.length-a[1].sources.length||b[1].n-a[1].n);
 return `<div class="card"><b>Waar praat de media over? (laatste 14 dagen)</b><div class="meta">${by.slice(0,30).map(([t,e])=>`<span><b>${esc(t)}</b> ${e.n}x · ${e.sources.length} bron${e.sources.length>1?"nen":""}</span>`).join("")||"–"}</div>
 <div class="src" style="margin-top:6px">Let op: veel media-aandacht betekent meestal dat het publiek al mee is. Op de radar kost het daarom punten. In <b>Resultaten</b> zie je na een paar maanden of de media volgen had gewerkt.</div></div>
 <div class="card">${D.med.items.map(i=>`<div class="al"><div class="d">${esc(i.date)} · ${esc(i.source)}</div><a href="${esc(i.url)}" target="_blank">${esc(i.title)}</a><br>${i.tickers.map(t=>`<span class="badge">${esc(t)}</span>`).join("")}</div>`).join("")||'<div class="empty">Geen vermeldingen.</div>'}</div>
 <div class="src">Bronnen: ${esc(D.med.feeds.join(" · "))}. Toevoegen: config.json → radar → media → "Naam": "RSS-url" (YouTube: https://www.youtube.com/feeds/videos.xml?channel_id=UC…).</div>`}
function res(){const S=D.track.summary;const cell=x=>x?`<b class="${cls(x.avg)}">${pct(x.avg)}</b><br><span class="src">${(x.hit*100).toFixed(0)}% wint · n=${x.n}</span>`:'<span class="src">–</span>';
 const sig=[...D.track.signals].reverse().slice(0,120);
 return `<div class="card"><b>Werkt het? Rendement t.o.v. S&amp;P 500 (SPY)</b>
 <table style="width:100%;border-collapse:collapse;margin-top:8px;font-size:13px"><tr style="color:var(--mu);text-align:left"><th>Signaal</th><th>nu</th><th>1 mnd</th><th>3 mnd</th><th>6 mnd</th></tr>
 ${S.map(r=>`<tr style="border-top:1px solid var(--line)"><td>${esc(r.label)}<br><span class="src">${r.n} signalen</span></td><td>${cell(r.now)}</td><td>${cell(r.r1m)}</td><td>${cell(r.r3m)}</td><td>${cell(r.r6m)}</td></tr>`).join("")}</table>
 <div class="src" style="margin-top:8px">Elk signaal wordt bewaard met de koers van die dag. Na 1, 3 en 6 maanden wordt het rendement vastgezet, min wat de S&amp;P 500 in dezelfde periode deed. "% wint" = deel van de signalen dat de index versloeg. Pas na 30+ signalen per soort zegt dit echt iets.</div></div>
 <div class="card"><b>Laatste signalen</b>${sig.map(s=>`<div class="al"><div class="d">${esc(s.d)} · ${esc((S.find(x=>x.kind===s.k)||{}).label||s.k)}</div><a href="#" onclick="jump('${esc(s.t)}');return false"><b>${esc(s.t)}</b></a> ${s.s!=null?`· score ${s.s} `:""}· ${esc(s.n||"")} · ${s.xnow!=null?`t.o.v. SPY <b class="${cls(s.xnow)}">${pct(s.xnow)}</b>`:'<span class="src">nog geen koers</span>'}</div>`).join("")||'<div class="empty">Nog geen signalen: de eerste verschijnen na de volgende run.</div>'}</div>`}
function radar(){const rows=D.rows.filter(r=>r.c.length&&match(r));return rows.length?rows.map(card).join(""):`<div class="empty">Geen kandidaten met deze filters.</div>`}
function cal(){const ev=[];D.rows.filter(match).forEach(r=>r.c.forEach(c=>{if(c.a)ev.push({r,c})}));
 ev.sort((x,y)=>x.c.a.localeCompare(y.c.a));let m="",h="";
 ev.forEach(({r,c})=>{const mm=new Date(c.a).toLocaleDateString("nl-BE",{month:"long",year:"numeric"});if(mm!==m){m=mm;h+=`<div class="month">${mm}</div>`}
  h+=`<div class="row" onclick="jump('${r.t}')"><div class="d">${esc(c.wl)}</div><div class="x"><b>${esc(r.t)}</b> · ${esc(c.l)}<br><span class="src">${esc(r.n)} · score ${r.s}</span></div></div>`});
 return h||`<div class="empty">Geen gedateerde events.</div>`}
function alerts(){return D.alerts.length?`<div class="card">${D.alerts.map(a=>`<div class="al"><div class="d">${esc(a.date.replace("T"," "))}</div><b>${esc(a.title)}</b><br>${esc(a.body)}</div>`).join("")}</div>`:`<div class="empty">Nog geen alerts.</div>`}
function watch(){const rows=D.rows.filter(r=>r.w);return rows.length?rows.map(card).join(""):`<div class="empty">Zet tickers in companies.txt om ze altijd te volgen.</div>`}
function info(){const s=D.stats;return `<div class="card"><h3 style="margin-top:0">Analisten-tracker (eerste tabs)</h3>
<ul><li><b>Bronnen (gratis)</b>: Google News-headlines per gevolgde analist, per firma en per (firma, aandeel), elke run aangevuld met een stuk historiek (maand per maand terug) tot ${(A.info||{}).years||5} jaar ver. Optioneel: gratis API-keys van Financial Modeling Prep (FMP_API_KEY, geeft analistnamen) en Finnhub (FINNHUB_API_KEY), en analyst_ratings.csv voor ratings die je zelf toevoegt.</li>
<li><b>Toewijzing</b>: veel headlines noemen enkel de firma ("Citi upgrades Dell to Buy"). Zo'n rating wordt aan een analist gekoppeld als die het aandeel bij die firma volgt (gezien in het nieuws, via FMP of in config.json). Dat staat er dan bij als "via firma".</li>
<li><b>Meting</b>: koers op de ratingdag tegenover 12 maanden later (of vandaag), in de richting van de rating, en t.o.v. de S&amp;P 500. Ratings tellen mee vanaf 30 dagen oud; herhalingen binnen 30 dagen tellen één keer.</li>
<li><b>Analisten volgen</b>: config.json → radar → analysts → "Naam": {"firms": ["Firma"], "tickers": [optioneel]}. Push bij nieuwe ratings van gevolgde analisten.</li>
<li><b>⭐ Mijn lijst</b>: analisten die je vastpint staan altijd bovenaan de eerste tab, ook met een lage score of weinig ratings. Vastpinnen kan met de ster of in de tab Mijn lijst (bewaard in deze browser); zet ze in config.json → analysts_pinned om ze ook op de server te laten opzoeken. Analisten die vaak in het nieuws opduiken worden automatisch mee opgevolgd.</li>
<li><b>⚡ Strong Buy / Strong Sell</b> (ook conviction list, top pick, focus list) krijgen een gevuld label, dubbele driehoek ▲▲/▼▼ en een eigen succesmeting.</li>
<li><b>🎯 Koersdoelen</b>: opwaarts potentieel op de ratingdag, of het doel binnen 12 maanden gehaald werd (en na hoeveel dagen) en de afwijking na 12 maanden. Koersdoelen van vóór een aandelensplitsing worden omgerekend.</li>
<li><b>💰 Signalen volgen</b>: per analist het rendement als je elk signaal had gevolgd (gelijk gewicht per aandeel, Buy = kopen, Sell = short, Hold = niets, een call vervalt na 12 maanden) t.o.v. de S&amp;P 500, per jaar. Sorteer de ranglijst hierop en kies "Ontdekt" om sterke analisten te vinden die nog niet in je lijst staan.</li>
<li><b>Meer data</b>: naast analisten en firma's zoekt de server ook per site (TipRanks, TheFly, MarketBeat, Benzinga, …), per populair aandeel en maand per maand terug in de tijd. Analisten die vaak opduiken worden automatisch gevolgd, de best scorende eerst.</li>
<li><b>🚀 Kansen</b>: aandelen waar de beste analisten (top op score + vastgepind) recent positief over zijn, gerangschikt op een kansscore. Met filters "nog niet gestegen" en "2+ top-analisten". De server zoekt die top-analisten elke run apart op (laatste 2 dagen) zodat nieuwe calls snel binnenkomen, en stuurt een push bij een nieuwe call en bij clusters.</li>
<li><b>📊 Aandelen</b>: per aandeel de huidige meningen van de gevolgde analisten (laatste 12 maanden), met gemiddeld koersdoel en upside.</li></ul>
<p class="src">Headlines zijn niet volledig: de ratings hier zijn een gratis benadering, geen volledige database zoals betaalde diensten.</p></div>
<div class="card"><h3 style="margin-top:0">Wat doet de radar?</h3>
<p>Elke run (om de 2 uur op weekdagen) scant de radar automatisch:</p><ul>
<li><b>SEC full-text search</b> over alle verse 8-K/6-K persberichten: PDUFA-data, verwachte topline-resultaten, advisory committees, CHMP/EU-beslissingen, “strategic alternatives”, ongevraagde overnamebiedingen, Breakthrough/Priority Review. Alleen zinnen met een <i>toekomstige</i> datum tellen.</li>
<li><b>ClinicalTrials.gov</b>: fase 3-studies van beursgenoteerde sponsors waarvan de primaire afronding net voorbij is of eraan komt → resultaten volgen meestal binnen 1-4 maanden.</li>
<li><b>Google News</b>: marktbrede catalyst-headlines, plus per kandidaat hoeveel er al over geschreven wordt.</li>
<li><b>Koers & insiders</b>: is het aandeel al opgelopen? Kopen insiders met eigen geld (Form 4)?</li>
<li><b>Bekende beleggers (13F)</b>: elk kwartaal de volledige portefeuille van o.a. Stan Druckenmiller (Duquesne). Nieuwe of bijgekochte positie in een radar-kandidaat = extra punten; verkopen of puts = minpunten. Push zodra een nieuwe 13F verschijnt. Uit te breiden in config.json → radar → gurus.</li>
<li><b>Grote beleggers</b>: nieuwe of groeiende belangen ≥5% (Schedule 13G/13D). Extra gewicht voor activisten (13D) en biotech-specialisten (RA Capital, Baker Bros, Perceptive, Deerfield, RTW …); afbouw telt negatief.</li>
<li><b>Insiders, marktbreed</b> (tab Insiders): clusters van insider-aankopen en CEO/CFO-aankopen ≥ $100k, met eigen score (insiders + cijfers + koers + andere smart money).</li>
<li><b>Politici</b> (tab Politici): aandelentransacties van leden van het Amerikaanse Huis, o.a. Nancy Pelosi.</li>
<li><b>Cijfers per kwartaal en jaar</b> (SEC XBRL): omzetgroei (versnelt of vertraagt), winstgevendheid, vrije kasstroom en verwatering tellen mee in de score.</li>
<li><b>Media</b> (tab Media): YouTube (o.a. Stijn Bynens, CNBC), podcasts (De Beursvoyeurs, Thomas Guenter, Goldman Sachs Exchanges) en CNBC. Veel aandacht kost punten (publiek is al mee).</li>
<li><b>Resultaten</b>: elk signaal wordt bijgehouden en na 1/3/6 maanden vergeleken met de S&amp;P 500.</li>
${s.ai?"<li><b>Claude</b> leest het bewijs van de top-kandidaten en schrijft een korte thesis + inschatting of het al ingeprijsd is.</li>":"<li><i>Optioneel:</i> zet een ANTHROPIC_API_KEY secret om Claude per top-kandidaat een thesis te laten schrijven.</li>"}</ul>
<h3>Score (0-100)</h3><ul><li><b>catalyst</b>: soort event × timing (sweet spot: 2 weken – 4 maanden ervoor)</li><li><b>size</b>: small/mid caps bewegen het hardst op één event</li><li><b>priced</b>: nog niet gestegen in 3 maanden = publiek nog niet ingespeeld</li><li><b>attention</b>: weinig headlines = onder de radar</li><li><b>insiders</b>, <b>holders</b> (grote beleggers), <b>gurus</b> (13F) en <b>stack</b> (meerdere catalysts)</li></ul>
<p><b style="color:#2ecc8f">Hot</b> ≥ 72 · <b>Radar</b> ≥ 55 · push-alert vanaf ${D.alertMin} (+ aftelling 14 en 3 dagen voor een exacte datum).</p>
<p style="color:#ffc78a">⚠ Binaire events (FDA, studieresultaten) kunnen ook 30-70% koersverlies geven. Dit is een onderzoekstool, geen beleggingsadvies — lees altijd de bron.</p>
<p class="src">Laatste run: ${s.sec} SEC-hits, ${s.trials} studies, ${s.news} nieuws-hits, ${s.companies} bedrijven, ${s.seconds}s.</p>
${D.errors.length?`<details><summary>Waarschuwingen (${D.errors.length})</summary><ul>${D.errors.map(e=>`<li>${esc(e)}</li>`).join("")}</ul></details>`:""}</div>`}
const CH={new:"🆕 Nieuwe posities",added:"➕ Bijgekocht (≥ +20% aandelen)",reduced:"➖ Afgebouwd (≥ −20%)",sold:"❌ Volledig verkocht",held:"Grootste posities (ongewijzigd)"};
function gurus(){if(!D.gurus.length)return`<div class="empty">Geen 13F-data. Voeg beleggers toe in config.json → radar → gurus.</div>`;
 const onRadar=new Set(D.rows.filter(r=>r.c.length).map(r=>r.t));
 return D.gurus.map(g=>`<div class="card"><div class="tk">💼 ${esc(g.g)}</div><div class="nm">13F per ${esc(g.per)} (vorige: ${esc(g.prev||"–")}) · gepubliceerd ${esc(g.filed)} · ${money(g.tot)} · ${g.n} posities · <a href="${g.url}" target="_blank">SEC</a></div>
 ${["new","added","reduced","sold","held"].map(ch=>{const ps=g.p.filter(p=>p.ch===ch).slice(0,ch==="held"?10:40);if(!ps.length)return"";
  return `<div class="cat"><b>${CH[ch]}</b><ul>${ps.map(p=>`<li>${p.t?`<a href="#" onclick="jump('${esc(p.t)}');return false"><b>${esc(p.t)}</b></a>`:""} ${esc(p.n)}${p.pc?` <span class="badge">${esc(p.pc)}</span>`:""} · ${money(p.v)}${ch!=="sold"?` · ${(p.w*100).toFixed(1)}%`:""}${p.cp!=null&&ch!=="sold"&&ch!=="new"?` · aandelen ${p.cp>0?"+":""}${(p.cp*100).toFixed(0)}%`:""}${onRadar.has(p.t)?' <span class="badge" style="background:#173a2c;color:#2ecc8f">🎯 op radar</span>':""}</li>`).join("")}</ul></div>`}).join("")}
 <div class="src" style="margin-top:8px">Een 13F toont posities op het einde van het kwartaal en verschijnt tot 45 dagen later: het is een vertraagd beeld. Alleen Amerikaans genoteerde posities; shorts zijn niet zichtbaar.</div></div>`).join("")}
/* ---------------- Analisten (first tabs) ---------------- */
const A=D.ana||{leaders:[],feed:[],px:{},names:{},last:{},seen:[],info:{}};
const RL={SB:"Strong Buy",B:"Buy",H:"Hold",S:"Sell",SS:"Strong Sell"};
const RCOL={SB:"#2ecc8f",B:"#2ecc8f",H:"#8b9bb3",S:"#ff6b6b",SS:"#ff6b6b"};
const DIR={SB:1,B:1,H:0,S:-1,SS:-1},STRONG=new Set(["SB","SS"]);
const ACT={up:"⬆ upgrade",down:"⬇ downgrade",init:"★ start dekking",main:"herhaalt",pt_up:"koersdoel ↑",pt_down:"koersdoel ↓",pt:"koersdoel"};
const SRC={news:"nieuws",fmp:"FMP",finnhub:"Finnhub",manual:"handmatig"};
const PTC="#ffb020";
let sel=null, selT=null, rq="", rflags=new Set(["fol"]), sq="", sflags=new Set(["top"]), ssort="buys", lsort="score", lscope="all", lq="", curAll=false, kdays=30, kflags=new Set(), kq="";
/* pinned analysts: config.json (server, for everyone) + this browser (localStorage) */
const PIN_KEY="stcks_pinned";
let myPins=[];try{myPins=JSON.parse(localStorage.getItem(PIN_KEY)||"[]")}catch(e){}
const cfgPins=new Set((A.info||{}).pinned||[]);
const savePins=()=>{try{localStorage.setItem(PIN_KEY,JSON.stringify(myPins))}catch(e){}};
const LB={};(A.leaders||[]).forEach(l=>LB[l.a.toLowerCase()]=l);
const findL=a=>LB[String(a).toLowerCase()];
const isPinned=a=>cfgPins.has(a)||myPins.some(x=>x.toLowerCase()===String(a).toLowerCase());
const allPins=()=>[...new Set([...cfgPins,...myPins])];
function togglePin(a){const i=myPins.findIndex(x=>x.toLowerCase()===a.toLowerCase());if(i>=0)myPins.splice(i,1);else if(!cfgPins.has(a))myPins.push(a);savePins();draw()}
const RANK={};(A.leaders||[]).filter(l=>l.score!=null).forEach((l,i)=>RANK[l.a]=i+1);

const tip=document.createElement("div");tip.id="tip";document.body.appendChild(tip);
document.addEventListener("pointerover",e=>{const t=e.target.closest&&e.target.closest("[data-tip]");if(t){tip.innerHTML=t.dataset.tip;tip.style.display="block"}});
document.addEventListener("pointerout",e=>{const t=e.target.closest&&e.target.closest("[data-tip]");if(t&&!t.contains(e.relatedTarget))tip.style.display="none"});
document.addEventListener("pointermove",e=>{if(tip.style.display==="block"){tip.style.left=Math.max(4,Math.min(innerWidth-tip.offsetWidth-8,e.clientX+12))+"px";tip.style.top=Math.max(4,Math.min(innerHeight-tip.offsetHeight-6,e.clientY+14))+"px"}});
const tri=(x,y,r,up,f,ring)=>up?`<path d="M${x},${y-r-1} L${x+r+1},${y+r} L${x-r-1},${y+r} Z" fill="${f}" stroke="${ring}" stroke-width="2"/>`:`<path d="M${x},${y+r+1} L${x+r+1},${y-r} L${x-r-1},${y-r} Z" fill="${f}" stroke="${ring}" stroke-width="2"/>`;
const shape=(c,x,y,r)=>{const d=DIR[c]??0,f=RCOL[c]||"#8b9bb3";
 if(STRONG.has(c))return tri(x,y+(d>0?4:-4),r,d>0,f,"#131a26")+tri(x,y+(d>0?-4:4),r,d>0,f,"#131a26");
 if(d)return tri(x,y,r,d>0,f,"#131a26");
 return`<circle cx="${x}" cy="${y}" r="${r}" fill="${f}" stroke="#131a26" stroke-width="2"/>`};
const sym=c=>c==="SB"?"▲▲":c==="SS"?"▼▼":(DIR[c]??0)>0?"▲":(DIR[c]??0)<0?"▼":"●";
const rbadge=c=>c?`<span class="rt ${c}">${sym(c)} ${RL[c]}</span>`:`<span class="rt">–</span>`;
const pct1=v=>v==null?"–":(v>0?"+":"")+(v*100).toFixed(1)+"%";
const pct0=v=>v==null?"–":(v*100).toFixed(0)+"%";
const nm=t=>A.names[t]||"";
const fmtP=v=>(+v).toLocaleString("en-US",{maximumFractionDigits:2});
const scCls=s=>s==null?"Watch":s>=60?"Hot":s>=50?"Radar":"Watch";
function ptInfo(r,short){if(!r.pt)return"";let s=`🎯 <b>$${fmtP(r.pt)}</b>`;
 if(r.ppt)s+=` <span class="src">(was $${fmtP(r.ppt)}, ${pct1(r.pt/r.ppt-1)})</span>`;
 if(r.pta&&Math.abs(r.pta-r.pt)>0.01)s+=` <span class="src">= $${fmtP(r.pta)} na split</span>`;
 if(r.up0!=null)s+=`${short?"<br>":" · "}upside toen <b class="${cls(r.up0)}">${pct1(r.up0)}</b>`;
 if(r.pth===true)s+=` · <span class="pos">✓ gehaald${r.ptd!=null?" na "+r.ptd+" d":""}</span>`;else if(r.pth===false)s+=` · <span class="neg">✗ niet gehaald</span>`;
 return s}
function niceTicks(mn,mx,n){const raw=(mx-mn)/n,mag=Math.pow(10,Math.floor(Math.log10(raw||1))),st=[1,2,2.5,5,10].map(x=>x*mag).find(x=>x>=raw)||raw;
 const out=[];for(let v=Math.ceil(mn/st)*st;v<=mx+1e-9;v+=st)out.push(+v.toFixed(6));return out}
const fmtN=v=>Math.abs(v)>=1000?(v/1000).toFixed(1).replace(/\.0$/,"")+"k":Math.abs(v)>=100?v.toFixed(0):v.toFixed(2).replace(/\.00$/,"");
const star=a=>`<span class="star ${isPinned(a)?"on":""}" title="${isPinned(a)?"Vastgepind":"Vastpinnen bovenaan"}" onclick="event.stopPropagation();togglePin(${esc(JSON.stringify(a))})">${isPinned(a)?"★":"☆"}</span>`;

function priceChart(t,rows){const P=A.px[t];
 if(!P||!P.c||P.c.length<3)return`<div class="src" style="margin-top:8px">Nog geen koersdata voor ${esc(t)} (volgt bij een volgende run).</div>`;
 const W=680,H=260,L=48,R=12,T=12,B=26,d0=new Date(P.d0).getTime(),xs=P.o.map(o=>d0+o*864e5),x0=xs[0],x1=xs[xs.length-1];
 const mine=rows.filter(r=>r.t===t&&new Date(r.d).getTime()>=x0).sort((a,b)=>a.d.localeCompare(b.d));
 const pts=mine.filter(r=>r.p0&&r.code),pts2=mine.filter(r=>r.pta);
 let mn=Math.min(...P.c,...pts.map(r=>r.p0),...pts2.map(r=>r.pta)),mx=Math.max(...P.c,...pts.map(r=>r.p0),...pts2.map(r=>r.pta));const pad=(mx-mn)*.08||1;mn-=pad;mx+=pad;
 const X=v=>L+(v-x0)/((x1-x0)||1)*(W-L-R),Y=v=>T+(1-(v-mn)/(mx-mn))*(H-T-B);
 const line=P.c.map((c,i)=>(i?"L":"M")+X(xs[i]).toFixed(1)+","+Y(c).toFixed(1)).join("");
 const yt=niceTicks(mn,mx,4).map(v=>`<line x1="${L}" x2="${W-R}" y1="${Y(v)}" y2="${Y(v)}" stroke="#223047" stroke-width="1"/><text x="${L-6}" y="${Y(v)+4}" text-anchor="end" fill="#8b9bb3" font-size="11">${fmtN(v)}</text>`).join("");
 const span=(x1-x0)/864e5,xt=[],s0=new Date(x0);
 for(let d=new Date(s0.getFullYear(),s0.getMonth()+1,1);d.getTime()<=x1;d=new Date(d.getFullYear(),d.getMonth()+1,1)){const m=d.getMonth();
  if(span>1100?m===0:span>400?m%3===0:true)xt.push(d)}
 const xl=xt.map(d=>`<text x="${X(d.getTime())}" y="${H-8}" text-anchor="middle" fill="#8b9bb3" font-size="11">${span>1100?d.getFullYear():d.toLocaleDateString("nl-BE",{month:"short",year:"2-digit"})}</text>`).join("");
 /* price target: a step line from each new target until the next one (or today) */
 let ptl="",ptm="";pts2.forEach((r,i)=>{const xa=X(new Date(r.d).getTime()),xb=i+1<pts2.length?X(new Date(pts2[i+1].d).getTime()):X(x1),y=Y(r.pta);
  ptl+=`<line x1="${xa.toFixed(1)}" x2="${xb.toFixed(1)}" y1="${y.toFixed(1)}" y2="${y.toFixed(1)}" stroke="${PTC}" stroke-width="2" stroke-dasharray="5 4"/>`;
  if(i+1<pts2.length)ptl+=`<line x1="${xb.toFixed(1)}" x2="${xb.toFixed(1)}" y1="${y.toFixed(1)}" y2="${Y(pts2[i+1].pta).toFixed(1)}" stroke="${PTC}" stroke-width="1" stroke-dasharray="2 3" opacity=".6"/>`;
  const tp=esc(`<b>Koersdoel ${esc(r.d)}</b><br>$${fmtP(r.pt)}${r.pta!==r.pt?` (na split $${fmtP(r.pta)})`:""}${r.up0!=null?`<br>upside toen ${pct1(r.up0)}`:""}${r.pth===true?`<br>✓ gehaald na ${r.ptd} dagen`:r.pth===false?"<br>✗ niet gehaald binnen 12 mnd":"<br>loopt nog"}`);
  ptm+=`<g data-tip="${tp}"><circle cx="${xa.toFixed(1)}" cy="${y.toFixed(1)}" r="11" fill="transparent"/><path d="M${xa.toFixed(1)},${(y-6).toFixed(1)} l6,6 l-6,6 l-6,-6 Z" fill="${PTC}" stroke="#131a26" stroke-width="2"/></g>`});
 const mk=pts.map(r=>{const x=X(new Date(r.d).getTime()),y=Y(r.p0);
  const tp=esc(`<b>${esc(r.d)} · ${esc(r.a)}</b> (${esc(r.f)})<br>${esc(ACT[r.act]||"")} ${sym(r.code)} ${esc(RL[r.code]||"")}${r.pt?` · koersdoel $${fmtP(r.pt)}`:""}<br>koers toen $${fmtN(r.p0)} · daarna ${pct1(r.ret)}${r.x!=null?` (${pct1(r.x)} vs S&amp;P)`:""}${r.via==="firm"?"<br><i>toegewezen via firma</i>":""}`);
  return`<g data-tip="${tp}"><circle cx="${x}" cy="${y}" r="12" fill="transparent"/>${shape(r.code,+x.toFixed(1),+y.toFixed(1),STRONG.has(r.code)?6:5)}</g>`}).join("");
 window._pc={X,Y,xs,c:P.c,t,L,W,R};
 return`<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Koers ${esc(t)} met ratings en koersdoelen" onpointermove="pcMove(event,this)" onpointerleave="pcLeave(this)">
 ${yt}${ptl}<path d="${line}" fill="none" stroke="#4ea1ff" stroke-width="2" stroke-linejoin="round"/>${xl}
 <line class="xh" x1="0" x2="0" y1="${T}" y2="${H-B}" stroke="#8b9bb3" stroke-width="1" stroke-dasharray="3 3" visibility="hidden"/><circle class="xd" r="4" fill="#4ea1ff" stroke="#131a26" stroke-width="2" visibility="hidden"/>
 ${ptm}${mk}</svg>
 <div class="src">${esc(t)} ${esc(nm(t))} · <span style="color:#4ea1ff">━ koers</span> · <span style="color:${PTC}">╍ ◆ koersdoel</span> · <span style="color:#2ecc8f">▲ Buy ▲▲ Strong Buy</span> · ● Hold · <span style="color:#ff6b6b">▼ Sell ▼▼ Strong Sell</span> (op de koers van de ratingdag)</div>`}
function pcMove(e,svg){const p=window._pc;if(!p||e.target.closest("[data-tip]"))return;const b=svg.getBoundingClientRect(),vx=(e.clientX-b.left)/b.width*p.W;
 if(vx<p.L||vx>p.W-p.R){pcLeave(svg);return}
 let lo=0,hi=p.xs.length-1;const tx=p.xs[0]+(vx-p.L)/(p.W-p.L-p.R)*(p.xs[p.xs.length-1]-p.xs[0]);
 while(hi-lo>1){const m=(lo+hi)>>1;if(p.xs[m]<tx)lo=m;else hi=m}const i=Math.abs(p.xs[lo]-tx)<Math.abs(p.xs[hi]-tx)?lo:hi;
 const x=p.X(p.xs[i]),y=p.Y(p.c[i]),xh=svg.querySelector(".xh"),xd=svg.querySelector(".xd");
 xh.setAttribute("x1",x);xh.setAttribute("x2",x);xh.setAttribute("visibility","visible");xd.setAttribute("cx",x);xd.setAttribute("cy",y);xd.setAttribute("visibility","visible");
 tip.innerHTML=`<b>${esc(p.t)}</b> ${new Date(p.xs[i]).toLocaleDateString("nl-BE")}<br>$${fmtN(p.c[i])}`;tip.style.display="block"}
function pcLeave(svg){svg.querySelectorAll(".xh,.xd").forEach(n=>n.setAttribute("visibility","hidden"));tip.style.display="none"}

function resChart(rows){const m=rows.filter(r=>r.sret!=null&&r.age>=30).sort((a,b)=>a.d.localeCompare(b.d));
 if(m.length<2)return"";const W=680,H=170,L=48,R=12,T=10,B=22,n=m.length;
 const mx=Math.min(2,Math.max(.1,...m.map(r=>Math.abs(r.sret))));const Y=v=>T+(1-(Math.max(-mx,Math.min(mx,v))+mx)/(2*mx))*(H-T-B);
 const slot=(W-L-R)/n,bw=Math.max(2,Math.min(16,slot-2));
 const yt=niceTicks(-mx,mx,4).map(v=>`<line x1="${L}" x2="${W-R}" y1="${Y(v)}" y2="${Y(v)}" stroke="${v===0?"#8b9bb3":"#223047"}" stroke-width="1"/><text x="${L-6}" y="${Y(v)+4}" text-anchor="end" fill="#8b9bb3" font-size="11">${(v*100).toFixed(0)}%</text>`).join("");
 const bars=m.map((r,i)=>{const x=L+i*slot+(slot-bw)/2,y0=Y(0),y1=Y(r.sret),top=Math.min(y0,y1),h=Math.max(1,Math.abs(y1-y0)),st=STRONG.has(r.code);
  const tp=esc(`<b>${esc(r.d)} · ${esc(r.t)}</b> ${sym(r.code)} ${esc(RL[r.code]||"")}<br>resultaat ${pct1(r.sret)} in de richting van de rating${r.sx!=null?`<br>t.o.v. S&amp;P ${pct1(r.sx)}`:""} · ${r.done?"12 mnd afgesloten":"loopt nog ("+r.age+" d)"}`);
  return`<g data-tip="${tp}"><rect x="${(L+i*slot).toFixed(1)}" y="${T}" width="${slot.toFixed(1)}" height="${H-T-B}" fill="transparent"/><rect x="${x.toFixed(1)}" y="${top.toFixed(1)}" width="${bw.toFixed(1)}" height="${h.toFixed(1)}" rx="${Math.min(4,bw/2)}" fill="${r.sret>=0?"#2ecc8f":"#ff6b6b"}" opacity="${r.done?1:.55}"/>${st?`<text x="${(x+bw/2).toFixed(1)}" y="${(r.sret>=0?top-3:top+h+10).toFixed(1)}" text-anchor="middle" fill="#e6edf6" font-size="9">⚡</text>`:""}</g>`}).join("");
 return`<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Resultaat per rating">${yt}${bars}
 <text x="${L}" y="${H-6}" fill="#8b9bb3" font-size="11">${esc(m[0].d.slice(0,7))}</text><text x="${W-R}" y="${H-6}" text-anchor="end" fill="#8b9bb3" font-size="11">${esc(m[n-1].d.slice(0,7))}</text></svg>
 <div class="src">Elke staaf = één rating (oud → nieuw): koersverloop over max. 12 maanden in de richting van de rating (Buy: stijging = winst, Sell: daling = winst). ⚡ = Strong Buy/Sell. Lichter = nog geen 12 maanden oud.</div>`}

/* follow-the-signals portfolio vs S&P 500 */
function eqChart(pf){if(!pf||!pf.o||pf.o.length<3)return"";
 const W=680,H=210,L=48,R=12,T=12,B=26,d0=new Date(pf.d0).getTime(),xs=pf.o.map(o=>d0+o*864e5),x0=xs[0],x1=xs[xs.length-1];
 const all=[...pf.v,...pf.b];let mn=Math.min(...all),mx=Math.max(...all);const pad=(mx-mn)*.08||.05;mn-=pad;mx+=pad;
 const X=v=>L+(v-x0)/((x1-x0)||1)*(W-L-R),Y=v=>T+(1-(v-mn)/(mx-mn))*(H-T-B);
 const path=a=>a.map((v,i)=>(i?"L":"M")+X(xs[i]).toFixed(1)+","+Y(v).toFixed(1)).join("");
 const yt=niceTicks(mn-1,mx-1,4).map(v=>`<line x1="${L}" x2="${W-R}" y1="${Y(v+1)}" y2="${Y(v+1)}" stroke="${Math.abs(v)<1e-9?"#8b9bb3":"#223047"}" stroke-width="1"/><text x="${L-6}" y="${Y(v+1)+4}" text-anchor="end" fill="#8b9bb3" font-size="11">${(v>0?"+":"")+(v*100).toFixed(0)}%</text>`).join("");
 const span=(x1-x0)/864e5,xt=[],s0=new Date(x0);
 for(let d=new Date(s0.getFullYear(),s0.getMonth()+1,1);d.getTime()<=x1;d=new Date(d.getFullYear(),d.getMonth()+1,1)){const m=d.getMonth();if(span>1100?m===0:span>400?m%3===0:true)xt.push(d)}
 const xl=xt.map(d=>`<text x="${X(d.getTime())}" y="${H-8}" text-anchor="middle" fill="#8b9bb3" font-size="11">${span>1100?d.getFullYear():d.toLocaleDateString("nl-BE",{month:"short",year:"2-digit"})}</text>`).join("");
 const sw=(W-L-R)/Math.max(1,xs.length-1);
 const hov=xs.map((x,i)=>`<rect data-tip="${esc(`<b>${new Date(x).toLocaleDateString("nl-BE")}</b><br><span style='color:#4ea1ff'>signalen volgen</span> ${pct1(pf.v[i]-1)}<br>S&amp;P 500 ${pct1(pf.b[i]-1)}`)}" x="${(X(x)-sw/2).toFixed(1)}" y="${T}" width="${sw.toFixed(1)}" height="${H-T-B}" fill="transparent"/>`).join("");
 const lx=X(x1),lv=pf.v[pf.v.length-1],lb=pf.b[pf.b.length-1];
 return`<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Rendement als je de signalen volgt t.o.v. de S&amp;P 500">${yt}${xl}
 <path d="${path(pf.b)}" fill="none" stroke="#8b9bb3" stroke-width="1.6" stroke-dasharray="5 4"/><path d="${path(pf.v)}" fill="none" stroke="#4ea1ff" stroke-width="2.2" stroke-linejoin="round"/>
 <circle cx="${lx}" cy="${Y(lv)}" r="3.5" fill="#4ea1ff"/><circle cx="${lx}" cy="${Y(lb)}" r="3" fill="#8b9bb3"/>${hov}</svg>
 <div class="src"><span style="color:#4ea1ff">━ alle signalen volgen</span> (gelijk gewicht per aandeel: Buy = kopen, Sell = short, Hold = niets, een call vervalt na 12 maanden) · <span style="color:#8b9bb3">╍ S&amp;P 500</span>. Zonder kosten, dividenden of timing: een richtgetal.</div>`}

/* every signal on every stock: one lane per stock, colored by the call that was running */
function sigChart(rows){const R0=rows.filter(r=>r.code||r.pt).slice().sort((a,b)=>a.d.localeCompare(b.d));if(!R0.length)return"";
 const by={};R0.forEach(r=>(by[r.t]=by[r.t]||[]).push(r));
 const lanes=Object.keys(by).sort((a,b)=>by[b][by[b].length-1].d.localeCompare(by[a][by[a].length-1].d)).slice(0,60);
 const now=today.getTime(),x0=Math.min(...lanes.map(t=>new Date(by[t][0].d).getTime()))-15*864e5,x1=now;
 const W=680,L=62,Rr=12,T=8,lh=20,H=T+lanes.length*lh+24,X=v=>L+(v-x0)/((x1-x0)||1)*(W-L-Rr);
 const span=(x1-x0)/864e5,xt=[],s0=new Date(x0);
 for(let d=new Date(s0.getFullYear(),s0.getMonth()+1,1);d.getTime()<=x1;d=new Date(d.getFullYear(),d.getMonth()+1,1)){const m=d.getMonth();if(span>1100?m===0:span>400?m%3===0:span>120?true:false)xt.push(d)}
 const grid=xt.map(d=>`<line x1="${X(d.getTime()).toFixed(1)}" x2="${X(d.getTime()).toFixed(1)}" y1="${T}" y2="${H-22}" stroke="#223047" stroke-width="1"/><text x="${X(d.getTime()).toFixed(1)}" y="${H-8}" text-anchor="middle" fill="#8b9bb3" font-size="11">${span>1100?d.getFullYear():d.toLocaleDateString("nl-BE",{month:"short",year:"2-digit"})}</text>`).join("");
 const body=lanes.map((t,i)=>{const y=T+i*lh+lh/2,rs=by[t],cs=rs.filter(r=>r.code);let seg="";
  cs.forEach((r,j)=>{const a=new Date(r.d).getTime(),nx=j+1<cs.length?new Date(cs[j+1].d).getTime():now,b=Math.min(nx,a+365*864e5);
   seg+=`<rect x="${X(a).toFixed(1)}" y="${(y-4).toFixed(1)}" width="${Math.max(1,X(b)-X(a)).toFixed(1)}" height="8" rx="3" fill="${RCOL[r.code]}" opacity="${STRONG.has(r.code)?.55:.28}"/>`});
  const mk=rs.map(r=>{const x=X(new Date(r.d).getTime());
   const tp=esc(`<b>${esc(r.t)} · ${esc(r.d)}</b> (${esc(r.f)})<br>${esc(ACT[r.act]||"")} ${r.code?sym(r.code)+" "+esc(RL[r.code]):""}${r.pt?` · koersdoel $${fmtP(r.pt)}`:""}${r.up0!=null?` (${pct1(r.up0)})`:""}${r.sret!=null?`<br>resultaat ${pct1(r.sret)}${r.sx!=null?` (${pct1(r.sx)} vs S&amp;P)`:""}`:""}`);
   return`<g data-tip="${tp}" style="cursor:pointer" onclick="selT='${esc(r.t)}';draw();document.getElementById('pchart').scrollIntoView({behavior:'smooth',block:'start'})"><circle cx="${x.toFixed(1)}" cy="${y}" r="9" fill="transparent"/>${r.code&&(r.r||r.act==="up"||r.act==="down"||r.act==="init")?shape(r.code,+x.toFixed(1),y,STRONG.has(r.code)?4:4.5):`<path d="M${x.toFixed(1)},${y-4} l4,4 l-4,4 l-4,-4 Z" fill="${PTC}" stroke="#131a26" stroke-width="1.5"/>`}</g>`}).join("");
  return`<text x="4" y="${y+4}" fill="#e6edf6" font-size="12" font-weight="600" style="cursor:pointer" onclick="selT='${esc(t)}';draw();document.getElementById('pchart').scrollIntoView({behavior:'smooth',block:'start'})">${esc(t)}</text><line x1="${L}" x2="${W-Rr}" y1="${y}" y2="${y}" stroke="#1a2333" stroke-width="1"/>${seg}${mk}`}).join("");
 return`<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Alle signalen op alle aandelen">${grid}${body}<line x1="${X(now)}" x2="${X(now)}" y1="${T}" y2="${H-22}" stroke="#4ea1ff" stroke-width="1" stroke-dasharray="2 3"/></svg>
 <div class="src">Eén rij per aandeel (nieuwste bovenaan${Object.keys(by).length>60?`, 60 van ${Object.keys(by).length}`:""}). Balk = de lopende mening (<span style="color:#2ecc8f">groen Buy</span>, grijs Hold, <span style="color:#ff6b6b">rood Sell</span>, feller = Strong), max. 12 maanden. ▲/●/▼ = rating, <span style="color:${PTC}">◆</span> = enkel koersdoel. Klik voor de koersgrafiek.</div>`}

function mixBar(mix,small){const order=["SB","B","H","S","SS"],tot=order.reduce((s,k)=>s+(mix[k]||0),0);if(!tot)return"";
 return`<div class="mix"${small?' style="height:7px;max-width:240px"':""}>${order.filter(k=>mix[k]).map(k=>`<i data-tip="${esc(`${sym(k)} ${RL[k]}: ${mix[k]} (${Math.round(mix[k]/tot*100)}%)`)}" style="flex:${mix[k]};background:${RCOL[k]};opacity:${STRONG.has(k)?1:.6}"></i>`).join("")}</div>
 ${small?"":`<div class="src">${order.filter(k=>mix[k]).map(k=>`${sym(k)} ${RL[k]} ${mix[k]}`).join(" · ")}</div>`}`}

function lbRow(l){const hr=l.hr??null,rk=RANK[l.a];
 const extra=[l.sn?`<span data-tip="${esc(`Strong Buy/Sell calls: ${l.sn}, ${pct0(l.shr)} juist, gem. ${pct1(l.savg)}`)}">⚡ ${l.sn} strong · ${pct0(l.shr)}</span>`:"",l.ptn?`<span data-tip="${esc(`${l.ptn} koersdoelen beoordeeld, ${pct0(l.pthr)} gehaald binnen 12 mnd${l.ptdays!=null?`, mediaan ${l.ptdays} dagen`:""}`)}">🎯 ${pct0(l.pthr)} gehaald</span>`:"",
  pfOk(l)?`<span data-tip="${esc(`Alle signalen volgen: ${pct1(l.pf.ann)} per jaar, S&amp;P 500 ${pct1(l.pf.bann)} per jaar (over ${l.pf.yrs} jaar, totaal ${pct1(l.pf.tot)})`)}" class="${cls(l.pf.annx)}">💰 ${pct1(l.pf.annx)}/jr vs S&amp;P</span>`:""].filter(Boolean).join("");
 return`<div class="lb" onclick="sel=${esc(JSON.stringify(l.a))};selT=null;tab='ana';draw();scrollTo(0,0)">${star(l.a)}<div class="rk">${rk?"#"+rk:""}</div>
 <div class="sc ${scCls(l.score)}">${l.score??"–"}</div>
 <div class="x"><div class="tk">${esc(l.a)}${l.fol?"":l.auto?'<span class="badge">ontdekt · gevolgd</span>':'<span class="badge">ontdekt</span>'}</div><div class="nm">${esc(l.f)}${l.sec?" · "+esc(l.sec):""}</div>
 ${hr!=null?`<div class="hr"><i style="width:${(hr*100).toFixed(0)}%"></i></div>`:""}${extra?`<div class="lbx">${extra}</div>`:""}</div>
 <div style="text-align:right;font-size:12px;color:var(--mu)"><b style="color:var(--tx);font-size:14px">${hr!=null?pct0(hr):"–"}</b> succes<br>${l.avg!=null?`<b class="${cls(l.avg)}">${pct1(l.avg)}</b> / rating<br>`:""}${l.n} gemeten · ${l.n_all} totaal</div></div>`}
function pinPlaceholder(a){return`<div class="lb" onclick="tab='pin';draw()">${star(a)}<div class="rk"></div><div class="sc Watch">–</div><div class="x"><div class="tk">${esc(a)}</div><div class="nm">Nog geen ratings gevonden. ${cfgPins.has(a)?"Wordt gezocht.":"Zet de naam ook in config.json zodat de server ernaar zoekt (tab ⭐ Mijn lijst)."}</div></div></div>`}

const pfOk=l=>l&&l.pf&&l.pf.yrs>=0.5&&(l.n||0)>=((A.info||{}).min_n||3);
const LSORT={score:["Score",l=>l.score],pf:["💰 Winst signalen volgen",l=>pfOk(l)?l.pf.annx:null],avgx:["Gem. vs S&P",l=>l.n>=((A.info||{}).min_n||3)?l.avgx:null],
 hr:["Succes%",l=>l.n>=((A.info||{}).min_n||3)?l.hr:null],strong:["⚡ Strong calls",l=>l.sn>=2?l.savg:null],pt:["🎯 Koersdoel gehaald",l=>l.ptn>=3?l.pthr:null],n:["Meeste ratings",l=>l.n_all]};
function anaView(){if(sel)return anaDetail(sel);
 if(!D.ana)return`<div class="empty">De analisten-tracker heeft nog niet gedraaid. Start de workflow (Actions → Catalyst Radar → Run workflow).</div>`;
 const I=A.info||{},L=A.leaders||[],pins=allPins();
 const pinned=pins.map(a=>findL(a)?lbRow(findL(a)):pinPlaceholder(a)).join("");
 const rest=L.filter(l=>!isPinned(l.a));
 const ranked=rest.filter(l=>l.score!=null),few=rest.filter(l=>l.score==null&&l.fol),disc=rest.filter(l=>l.score==null&&!l.fol);
 const q=lq.toLowerCase(),inScope=l=>(lscope==="all"||(lscope==="fol"?(l.fol||isPinned(l.a)):!l.fol))&&(!q||(l.a+" "+l.f+" "+(l.sec||"")+" "+(l.cur||[]).map(c=>c.t).join(" ")).toLowerCase().includes(q));
 const custom=lsort!=="score"||lscope!=="all"||q;
 const key=LSORT[lsort][1],sorted=L.filter(inScope).filter(l=>key(l)!=null).sort((a,b)=>key(b)-key(a));
 const ctl=`<div class="filters"><input id="lq" placeholder="Zoek analist, firma of ticker…" value="${esc(lq)}" oninput="keepFocus('lq',v=>lq=v,this.value,this)">
 ${[["all","Alle"],["fol","Gevolgd + vastgepind"],["disc","Ontdekt (niet in je lijst)"]].map(([k,v])=>`<span class="chip ${lscope===k?"on":""}" onclick="lscope='${k}';draw()">${v}</span>`).join("")}</div>
 <div class="filters"><span class="src" style="align-self:center">Sorteer:</span>${Object.entries(LSORT).map(([k,v])=>`<span class="chip ${lsort===k?"on":""}" onclick="lsort='${k}';draw()">${esc(v[0])}</span>`).join("")}</div>`;
 const src=I.sources||{},bf=I.backfill_total?Math.round((1-(I.backfill_left||0)/I.backfill_total)*100):null;
 return`<div class="card"><b>🏆 Beste analisten, gemeten op hun eigen ratings</b>
 <div class="src" style="margin-top:4px">Score 0-100 = 60% succesratio (rating ging de goede kant op binnen 12 maanden) + 40% gemiddeld rendement t.o.v. de S&amp;P 500. Gerangschikt vanaf ${I.min_n||3} gemeten ratings. ⚡ = Strong Buy/Sell-calls, 🎯 = koersdoelen gehaald. ☆ = vastpinnen bovenaan.</div>
 <div class="meta"><span>ratings verzameld <b>${I.total||0}</b></span><span>nieuw deze run <b>${I.new||0}</b></span>${bf!=null?`<span>historiek (${I.years||5} jaar) <b>${bf}%</b> doorzocht</span>`:""}<span>bronnen <b>Google News${src.fmp?" · FMP":""}${src.finnhub?" · Finnhub":""}${src.csv?" · CSV":""}</b></span></div></div>
 ${ctl}
 ${pinned&&!custom?`<div class="month">⭐ Vastgepind</div>${pinned}`:""}
 ${custom?`<div class="month">${esc(LSORT[lsort][0])} · ${sorted.length} analisten</div>${sorted.slice(0,150).map(lbRow).join("")||'<div class="empty">Niemand met genoeg gemeten ratings voor deze sortering.</div>'}<div class="src">Enkel analisten met genoeg gemeten ratings (${(A.info||{}).min_n||3}+) voor deze maatstaf. Tip: "Ontdekt" + "💰 Winst signalen volgen" toont analisten buiten je lijst die het meest opbrengen; ☆ om ze vast te pinnen.</div>`:
 ranked.length?`<div class="month">Ranglijst</div>${ranked.map(lbRow).join("")}`:'<div class="empty">Nog geen analist met genoeg gemeten ratings. De historiek wordt elke run verder aangevuld.</div>'}
 ${!custom&&few.length?`<div class="month">Gevolgd, nog te weinig gemeten ratings</div>${few.map(lbRow).join("")}`:""}
 ${!custom&&disc.length?`<div class="month">Ontdekt in het nieuws</div>${disc.slice(0,40).map(lbRow).join("")}<div class="src">"Ontdekt · gevolgd" = vaak genoemd, de server zoekt nu ook actief naar hun ratings. ☆ om vast te pinnen.</div>`:""}`}

function anaDetail(a){const l=findL(a);if(!l){sel=null;return anaView()}
 const rows=A.feed.filter(r=>r.a===l.a).sort((x,y)=>y.d.localeCompare(x.d));
 const cnt={};rows.forEach(r=>{if(r.code||r.pt)cnt[r.t]=(cnt[r.t]||0)+1});
 const ticks=Object.keys(cnt).sort((x,y)=>(A.px[y]?1:0)-(A.px[x]?1:0)||cnt[y]-cnt[x]);
 if(!selT||!cnt[selT])selT=ticks[0]||null;
 const cur=l.cur||[];
 return`<span class="back" onclick="sel=null;draw()">← alle analisten</span>
 <div class="card"><div class="top">${star(l.a)}<div class="sc ${scCls(l.score)}">${l.score??"–"}</div><div style="flex:1;min-width:0"><div class="tk">${esc(l.a)}${RANK[l.a]?` <span class="src">#${RANK[l.a]}</span>`:""}${l.fol?"":'<span class="badge">ontdekt</span>'}</div><div class="nm">${esc(l.f)}${l.firms.length>1?` (ook: ${esc(l.firms.filter(f=>f!==l.f).join(", "))})`:""}${l.sec?" · "+esc(l.sec):""}</div></div></div>
 <div class="tiles"><div class="tile"><span>Succesratio</span><b>${pct0(l.hr)}</b><span>${l.hits||0} van ${l.n} juist</span></div>
 <div class="tile"><span>Gem. rendement / rating</span><b class="${cls(l.avg)}">${pct1(l.avg)}</b><span>max. 12 mnd</span></div>
 <div class="tile"><span>t.o.v. S&amp;P 500</span><b class="${cls(l.avgx)}">${pct1(l.avgx)}</b><span>${l.beat!=null?pct0(l.beat)+" klopt de index":"&nbsp;"}</span></div>
 <div class="tile"><span>Ratings</span><b>${l.n_all}</b><span>${l.named} op naam · ${l.n_all-l.named} via firma</span></div>
 <div class="tile strongt"><span>⚡ Strong Buy/Sell-calls</span><b>${l.sn||0}</b><span>${l.sn?`${pct0(l.shr)} juist · gem. ${pct1(l.savg)}`:"nog geen gemeten"}</span></div>
 <div class="tile ptt"><span>🎯 Koersdoel gehaald</span><b>${pct0(l.pthr)}</b><span>${l.ptn?`${l.ptn} doelen${l.ptdays!=null?` · mediaan ${l.ptdays} d`:""}`:"nog geen gemeten"}</span></div>
 <div class="tile ptt"><span>🎯 Gem. upside van doel</span><b>${pct1(l.ptup)}</b><span>${l.pterr!=null?`na 12 mnd gem. ${pct0(l.pterr)} ernaast`:"bij de rating"}</span></div>
 <div class="tile pft"><span>💰 Signalen volgen</span><b class="${cls(l.pf&&l.pf.ann)}">${l.pf?pct1(l.pf.ann)+"/jr":"–"}</b><span>${l.pf?`S&amp;P ${pct1(l.pf.bann)}/jr · ${l.pf.yrs} jaar`:"nog geen koersdata"}</span></div></div>
 ${mixBar(l.mix||{})}</div>
 ${l.pf?`<div class="card"><b>💰 Rendement als je alle signalen volgt</b> <span class="src">${pct1(l.pf.tot)} totaal vs S&amp;P ${pct1(l.pf.btot)} · nu ${l.pf.pos} posities</span>${eqChart(l.pf)}</div>`:""}
 <div class="card"><b>Alle signalen op alle aandelen</b>${sigChart(rows)||'<div class="src">Nog geen ratings.</div>'}</div>
 <div class="card" id="pchart"><b>Koers + ratings + koersdoelen</b><div class="meta">${ticks.slice(0,40).map(t=>`<span class="chip ${t===selT?"on":""}" onclick="selT='${esc(t)}';draw()">${esc(t)} <b>${cnt[t]}</b></span>`).join("")}</div>
 ${selT?priceChart(selT,rows):'<div class="empty">Nog geen ratings met koers.</div>'}</div>
 <div class="card"><b>Resultaat per rating</b>${resChart(rows)||'<div class="src">Nog te weinig ratings ouder dan 30 dagen.</div>'}</div>
 ${cur.length?curTable(l,cur):""}
 <div class="card"><b>Alle ratings (${rows.length})</b><table class="t"><tr><th>Datum</th><th>Aandeel</th><th>Actie</th><th>Koersdoel</th><th>Resultaat</th></tr>
 ${rows.slice(0,400).map(r=>`<tr class="${STRONG.has(r.code)?"strongrow":""}"><td>${esc(r.d)}<br><span class="src">${esc(SRC[r.src]||r.src||"")}${r.via==="firm"?" · via firma":""}</span></td><td><b>${esc(r.t)}</b><br><span class="src">${esc(r.f)}</span></td>
 <td>${esc(ACT[r.act]||"")}${r.pr&&r.pr!==r.r?` <span class="src">van ${esc(RL[r.pr])}</span>`:""}<br>${rbadge(r.code)}${r.u?` <a href="${esc(r.u)}" target="_blank" rel="noopener">bron</a>`:""}</td><td>${ptInfo(r,true)||"–"}</td>
 <td>${r.sret!=null?`<b class="${cls(r.sret)}">${pct1(r.sret)}</b>${r.sx!=null?`<br><span class="src">${pct1(r.sx)} vs S&amp;P</span>`:""}`:r.ret!=null?`<span class="src">koers ${pct1(r.ret)}</span>`:"–"}</td></tr>`).join("")}</table>
 <div class="src" style="margin-top:6px">"Via firma" = de bron noemde enkel de firma; toegewezen omdat ${esc(l.a)} dit aandeel bij ${esc(l.f)} volgt. Dubbele berichten over dezelfde rating (binnen 4 dagen) tellen één keer. Oude koersdoelen worden omgerekend bij aandelensplitsingen.</div></div>`}

function curTable(l,cur){const act=cur.filter(c=>!c.old),show=curAll?cur:act,cnt={};act.forEach(c=>cnt[c.code]=(cnt[c.code]||0)+1);
 return`<div class="card"><b>Huidige signalen op alle aandelen (${act.length})</b>
 <div class="meta">${["SB","B","H","S","SS"].filter(k=>cnt[k]).map(k=>`<span>${rbadge(k)} <b>${cnt[k]}</b></span>`).join("")}</div>
 <div class="filters"><span class="chip ${!curAll?"on":""}" onclick="curAll=false;draw()">Actueel (laatste 12 mnd)</span><span class="chip ${curAll?"on":""}" onclick="curAll=true;draw()">Alles, ook oudere (${cur.length})</span></div>
 <table class="t"><tr><th>Aandeel</th><th>Signaal</th><th>Koersdoel</th><th>Koers nu</th><th>Upside nu</th><th>Resultaat</th></tr>
 ${show.map(c=>`<tr class="${STRONG.has(c.code)?"strongrow":""}" style="cursor:pointer${c.old?";opacity:.55":""}" onclick="selT='${esc(c.t)}';draw();document.getElementById('pchart').scrollIntoView({behavior:'smooth',block:'start'})">
 <td><b>${esc(c.t)}</b> <span class="src">${c.n}×</span><br><span class="src">${esc(nm(c.t).slice(0,26))}</span></td>
 <td>${rbadge(c.code)}<br><span class="src">${esc(c.d)}${c.act==="up"||c.act==="down"||c.act==="init"?" · "+esc(ACT[c.act]):""}${c.pr&&c.pr!==c.code?" van "+esc(RL[c.pr]||""):""}${c.old?" · ouder dan 12 mnd":""}</span></td>
 <td>${c.pt?`$${fmtP(c.pt)}${c.ptd&&c.ptd!==c.d?`<br><span class="src">${esc(c.ptd)}</span>`:""}`:"–"}</td>
 <td>${c.px!=null?"$"+fmtN(c.px):"–"}${c.p0?`<br><span class="src">toen $${fmtN(c.p0)}</span>`:""}</td>
 <td class="${cls(c.up)}"><b>${pct1(c.up)}</b></td>
 <td>${c.snow!=null?`<b class="${cls(c.snow)}">${pct1(c.snow)}</b><br><span class="src">koers ${pct1(c.now)}</span>`:c.now!=null?`<span class="src">koers ${pct1(c.now)}</span>`:"–"}</td></tr>`).join("")||'<tr><td colspan="6" class="src">Geen signalen van de laatste 12 maanden.</td></tr>'}</table>
 <div class="src" style="margin-top:6px">Resultaat = koersverloop sinds het signaal tot vandaag, in de richting van de rating (bij Sell telt een daling als winst). Koersdoel = het laatste doel van ${esc(l.a)} op dat aandeel (max. 12 maanden oud), omgerekend bij splitsingen. Klik een rij voor de grafiek.</div></div>`}
function keepFocus(id,setter,val,el){setter(val);const p=el.selectionStart;draw();const i=$("#"+id);if(i){i.focus();i.setSelectionRange(p,p)}}
function ratView(){const fol=new Set((A.leaders||[]).filter(l=>l.fol||l.pin||isPinned(l.a)).map(l=>l.a));
 const q=rq.trim().toLowerCase();
 const rows=(A.feed||[]).filter(r=>{
  if(rflags.has("fol")&&!fol.has(r.a))return false;
  if(rflags.has("sb")&&r.code!=="SB")return false;if(rflags.has("ss")&&r.code!=="SS")return false;
  if(rflags.has("buy")&&!(DIR[r.code]>0))return false;if(rflags.has("hold")&&r.code!=="H")return false;if(rflags.has("sell")&&!(DIR[r.code]<0))return false;
  if(rflags.has("chg")&&!["up","down","init"].includes(r.act))return false;if(rflags.has("pt")&&!r.pt)return false;
  if(q&&!(r.t.toLowerCase()===q||(r.a||"").toLowerCase().includes(q)||r.f.toLowerCase().includes(q)||nm(r.t).toLowerCase().includes(q)))return false;
  return true});
 const chip=(k,l)=>`<span class="chip ${rflags.has(k)?"on":""}" onclick="rflags.has('${k}')?rflags.delete('${k}'):rflags.add('${k}');draw()">${l}</span>`;
 return`<div class="filters" style="margin-bottom:10px"><input id="rq" placeholder="Ticker, analist of firma…" value="${esc(rq)}" oninput="keepFocus('rq',v=>rq=v,this.value,this)">
 ${chip("fol","Gevolgd + vastgepind")}${chip("chg","Up/downgrades &amp; nieuw")}${chip("sb","▲▲ Strong Buy")}${chip("buy","▲ Buy")}${chip("hold","● Hold")}${chip("sell","▼ Sell")}${chip("ss","▼▼ Strong Sell")}${chip("pt","🎯 met koersdoel")}</div>
 <div class="card">${rows.slice(0,300).map(r=>`<div class="al ${STRONG.has(r.code)?"strongrow":""}"><div class="d">${esc(r.d)} · ${r.a?`<a href="#" onclick="sel=${esc(JSON.stringify(r.a))};selT='${esc(r.t)}';tab='ana';draw();scrollTo(0,0);return false">${esc(r.a)}</a>${isPinned(r.a)?" ★":""}${r.via==="firm"?" (via firma)":""} · `:""}${esc(r.f)} · ${esc(SRC[r.src]||r.src||"")}</div>
 <b>${esc(r.t)}</b> <span class="src">${esc(nm(r.t).slice(0,32))}</span> · ${esc(ACT[r.act]||"")} ${rbadge(r.code)}${r.pr&&r.pr!==r.r?` <span class="src">(was ${esc(RL[r.pr])})</span>`:""}${r.pt?` · ${ptInfo(r)}`:""}
 ${r.ret!=null?` · koers sindsdien <b class="${cls(r.ret)}">${pct1(r.ret)}</b>`:""}${r.h?`<br><span class="src">${r.u?`<a href="${esc(r.u)}" target="_blank" rel="noopener">${esc(r.h)}</a>`:esc(r.h)}</span>`:""}</div>`).join("")||'<div class="empty">Geen ratings met deze filters.</div>'}</div>
 <div class="src">${rows.length>300?`300 van ${rows.length} getoond. `:""}Bronnen: Google News-headlines (gratis), optioneel Financial Modeling Prep en Finnhub (gratis API-key), en analyst_ratings.csv voor handmatige aanvullingen.</div>`}

/* per stock: what do the best analysts say right now? */
function stkView(){const L=A.leaders||[],cut=new Date(today.getTime()-365*864e5).toISOString().slice(0,10);
 const top=new Set(L.filter(l=>l.score!=null).slice(0,15).map(l=>l.a));
 const use=l=>!sflags.has("top")||top.has(l.a)||isPinned(l.a)||(!top.size&&l.fol);
 const m={};L.filter(use).forEach(l=>(l.cur||[]).forEach(c=>{if(c.d<cut)return;(m[c.t]=m[c.t]||[]).push({...c,a:l.a,f:l.f,s:l.score})}));
 const q=sq.trim().toLowerCase();
 let rows=Object.entries(m).map(([t,ops])=>{const mix={};ops.forEach(o=>mix[o.code]=(mix[o.code]||0)+1);
  const pts=ops.filter(o=>o.pt).map(o=>o.pt),avg=pts.length?pts.reduce((a,b)=>a+b,0)/pts.length:null,last=A.last[t];
  const sc=ops.filter(o=>o.s!=null);
  return{t,ops,mix,avg,lo:pts.length?Math.min(...pts):null,hi:pts.length?Math.max(...pts):null,last,up:avg&&last?avg/last-1:null,
   bull:(mix.SB||0)*2+(mix.B||0)-(mix.S||0)-(mix.SS||0)*2,qual:sc.length?sc.reduce((a,o)=>a+o.s,0)/sc.length:0,strong:(mix.SB||0)+(mix.SS||0)}});
 rows=rows.filter(r=>(!sflags.has("two")||r.ops.length>=2)&&(!sflags.has("strong")||r.strong)&&(!q||r.t.toLowerCase()===q||nm(r.t).toLowerCase().includes(q)||r.ops.some(o=>o.a.toLowerCase().includes(q))));
 const key={buys:r=>-(r.bull*10+r.ops.length),upside:r=>-(r.up??-9),best:r=>-r.qual,strong:r=>-(r.strong*10+r.bull)}[ssort];
 rows.sort((a,b)=>key(a)-key(b));
 const chip=(k,l)=>`<span class="chip ${sflags.has(k)?"on":""}" onclick="sflags.has('${k}')?sflags.delete('${k}'):sflags.add('${k}');draw()">${l}</span>`;
 const sb=(k,l)=>`<span class="chip ${ssort===k?"on":""}" onclick="ssort='${k}';draw()">${l}</span>`;
 return`<div class="card"><b>📊 Wat zeggen de beste analisten per aandeel?</b><div class="src" style="margin-top:4px">Huidige mening (laatste 12 maanden) van ${sflags.has("top")?"de top-15 analisten + je vastgepinde":"alle gevolgde en ontdekte"} analisten, met hun gemiddeld koersdoel t.o.v. de laatste koers.</div></div>
 <div class="filters" style="margin-bottom:10px"><input id="sq" placeholder="Ticker of analist…" value="${esc(sq)}" oninput="keepFocus('sq',v=>sq=v,this.value,this)">
 ${chip("top","Top-15 + vastgepind")}${chip("two","Min. 2 analisten")}${chip("strong","⚡ met Strong Buy/Sell")}</div>
 <div class="filters" style="margin:-4px 0 10px"><span class="src" style="align-self:center">Sorteer:</span>${sb("buys","Meest bullish")}${sb("strong","⚡ Strong calls")}${sb("upside","Hoogste upside")}${sb("best","Beste analisten")}</div>
 ${rows.slice(0,150).map(r=>`<div class="card"><div class="top"><div style="flex:1;min-width:0"><div class="tk">${esc(r.t)} <span class="src" style="font-weight:400">${esc(nm(r.t).slice(0,40))}</span></div>
 <div class="meta"><span>analisten <b>${r.ops.length}</b></span>${r.last?`<span>koers <b>$${fmtN(r.last)}</b></span>`:""}${r.avg?`<span>🎯 gem. doel <b>$${fmtN(r.avg)}</b>${r.ops.filter(o=>o.pt).length>1?` <span class="src">($${fmtN(r.lo)}–$${fmtN(r.hi)})</span>`:""}</span>`:""}${r.up!=null?`<span>upside <b class="${cls(r.up)}">${pct1(r.up)}</b></span>`:""}${r.strong?`<span class="rt ${r.mix.SB?"SB":"SS"}">⚡ ${r.mix.SB?r.mix.SB+"× Strong Buy":""}${r.mix.SB&&r.mix.SS?" · ":""}${r.mix.SS?r.mix.SS+"× Strong Sell":""}</span>`:""}</div>
 ${mixBar(r.mix,true)}</div></div>
 <table class="t">${r.ops.sort((a,b)=>(b.s??-1)-(a.s??-1)).map(o=>`<tr class="${STRONG.has(o.code)?"strongrow":""}"><td><a href="#" onclick="sel=${esc(JSON.stringify(o.a))};selT='${esc(r.t)}';tab='ana';draw();scrollTo(0,0);return false">${esc(o.a)}</a>${isPinned(o.a)?" ★":""}<br><span class="src">${esc(o.f)}${o.s!=null?` · score ${o.s}`:""}</span></td><td>${rbadge(o.code)}<br><span class="src">${esc(o.d)}</span></td><td>${o.pt?"$"+fmtP(o.pt):"–"}<br><span class="${cls(o.up)}">${o.up!=null?pct1(o.up):""}</span></td></tr>`).join("")}</table></div>`).join("")||'<div class="empty">Nog geen huidige ratings met deze filters.</div>'}
 ${rows.length>150?`<div class="src">150 van ${rows.length} aandelen getoond.</div>`:""}`}

/* ⭐ Mijn lijst: analysts always shown on top of the first tab */
function addPin(){const i=$("#pinin"),v=(i.value||"").trim();if(!v)return;const known=(A.seen||[]).find(x=>x.toLowerCase()===v.toLowerCase())||v;
 if(!isPinned(known)){myPins.push(known);savePins()}i.value="";draw();const n=$("#pinin");if(n)n.focus()}
function copyPins(){const txt=`"analysts_pinned": ${JSON.stringify(allPins())},`;(navigator.clipboard?navigator.clipboard.writeText(txt):Promise.reject()).then(()=>{$("#cpok").textContent="✓ gekopieerd"},()=>{$("#cpok").textContent="selecteer en kopieer de tekst hierboven"})}
function pinView(){const I=A.info||{},pins=allPins(),repo=I.repo||"";
 const needCfg=myPins.filter(a=>!cfgPins.has(a)&&!(findL(a)&&(findL(a).fol||findL(a).auto)));
 return`<div class="card"><b>⭐ Mijn lijst</b><div class="src" style="margin-top:4px">Analisten op deze lijst staan altijd bovenaan de tab 🏆 Analisten, ook met een lage score, en hun ratings tellen mee bij "Gevolgd" in 📋 Ratings en 📊 Aandelen. Je kunt ook op ☆ klikken naast een naam.</div>
 <div class="filters" style="margin-top:10px"><input id="pinin" list="seenlist" placeholder="Naam analist, bv. Mark Miller" onkeydown="if(event.key==='Enter')addPin()"><span class="chip on" onclick="addPin()">＋ Toevoegen</span></div>
 <datalist id="seenlist">${(A.seen||[]).map(a=>`<option value="${esc(a)}">`).join("")}</datalist></div>
 <div class="card">${pins.length?pins.map(a=>{const l=findL(a);return`<div class="al" style="display:flex;gap:10px;align-items:center"><div style="flex:1"><b>${esc(a)}</b> ${l?`<span class="src">${esc(l.f)} · ${l.score!=null?"score "+l.score+(RANK[l.a]?" (#"+RANK[l.a]+")":""):"nog geen score"} · ${l.n_all} ratings${l.sn?` · ⚡ ${l.sn} strong`:""}${l.ptn?` · 🎯 ${pct0(l.pthr)} gehaald`:""}</span>`:'<span class="src">nog geen ratings gevonden</span>'}</div>
  ${cfgPins.has(a)?'<span class="badge">config.json</span>':`<span class="chip" onclick="togglePin(${esc(JSON.stringify(a))})">✕ verwijder</span>`}</div>`}).join(""):'<div class="empty">Nog niemand vastgepind.</div>'}</div>
 <div class="card"><b>Op alle toestellen + data laten verzamelen</b><div class="src" style="margin-top:4px">Deze lijst wordt in deze browser bewaard. Wil je ze op elk toestel zien${needCfg.length?`, en vooral: wil je dat de server ook ratings zoekt voor <b>${esc(needCfg.join(", "))}</b> (nu nog niet gevolgd)`:""}, plak dan deze regel in <code>config.json</code> onder <code>"radar": {</code>:</div>
 <pre style="white-space:pre-wrap;background:#0f1520;border:1px solid var(--line);border-radius:8px;padding:8px;font-size:12px">"analysts_pinned": ${esc(JSON.stringify(pins))},</pre>
 <span class="chip" onclick="copyPins()">📋 Kopieer</span> ${repo?`<a class="chip" href="https://github.com/${esc(repo)}/edit/main/config.json" target="_blank" rel="noopener">✏️ config.json bewerken op GitHub</a>`:""} <span id="cpok" class="src"></span>
 <div class="src" style="margin-top:6px">Tip: "Naam (Firma)" helpt bij gewone namen, bv. "Jane Doe (Wedbush)". Na de volgende run zoekt de server ook naar hun ratings en historiek.</div></div>`}
/* ---------------- Kansen: early buy signals from the best analysts ---------------- */
function topW(){const T={...((A.info||{}).top||{})};
 if(!Object.keys(T).length)(A.leaders||[]).filter(l=>l.score!=null&&l.score>=55).forEach(l=>T[l.a]=l.score/100);
 allPins().forEach(a=>{const l=findL(a);const n=l?l.a:a;if(T[n]==null)T[n]=Math.max(.3,((l&&l.score)||55)/100)});return T}
const KS={SB:2,B:1,H:0,S:-1,SS:-2};
function spark(t,sig){const P=A.px[t];if(!P||!P.c||P.c.length<4)return"";
 const d0=new Date(P.d0).getTime(),xs=P.o.map(o=>d0+o*864e5),from=today.getTime()-200*864e5;let i0=xs.findIndex(x=>x>=from);if(i0<0)i0=0;
 const X0=xs[i0],X1=xs[xs.length-1],cs=P.c.slice(i0),mn=Math.min(...cs),mx=Math.max(...cs),W=170,H=44;
 const X=v=>2+(v-X0)/((X1-X0)||1)*(W-4),Y=v=>3+(1-(v-mn)/((mx-mn)||1))*(H-6);
 const line=cs.map((c,i)=>(i?"L":"M")+X(xs[i0+i]).toFixed(1)+","+Y(c).toFixed(1)).join("");
 const mk=sig.filter(r=>new Date(r.d).getTime()>=X0&&r.p0).map(r=>shape(r.code,+X(new Date(r.d).getTime()).toFixed(1),+Y(r.p0).toFixed(1),3.5)).join("");
 return`<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" aria-label="Koers ${esc(t)} laatste 6 maanden"><path d="${line}" fill="none" stroke="#4ea1ff" stroke-width="1.6"/>${mk}</svg>`}
function kansView(){if(!D.ana)return`<div class="empty">De analisten-tracker heeft nog niet gedraaid.</div>`;
 const T=topW(),names=Object.keys(T),now=today.getTime(),cut=new Date(now-kdays*864e5).toISOString().slice(0,10);
 const last={};A.feed.forEach(r=>{if(r.a&&T[r.a]!=null&&r.code&&r.d>=cut){const k=r.t+"|"+r.a;if(!last[k]||r.d>last[k].d)last[k]=r}});
 const by={};Object.values(last).forEach(r=>(by[r.t]=by[r.t]||[]).push(r));
 let rows=Object.entries(by).map(([t,sig])=>{let sc=0;
  sig.forEach(r=>{const age=(now-new Date(r.d).getTime())/864e5,rec=1-.5*Math.min(1,age/kdays),dir=DIR[r.code]||0;
   let v=KS[r.code]||0;if(r.act==="up")v+=1;else if(r.act==="down")v-=1;else if(r.act==="init")v+=.5*dir;else if(r.act==="pt_up")v+=.3;else if(r.act==="pt_down")v-=.3;
   r._v=v*T[r.a]*rec;sc+=r._v});
  const bull=sig.filter(r=>(DIR[r.code]||0)>0).sort((a,b)=>a.d.localeCompare(b.d)),lp=A.last[t];
  const first=bull.find(r=>r.p0),mv=first&&lp?lp/first.p0-1:null;
  const tg=bull.filter(r=>r.pta||r.pt).map(r=>(r.pta||r.pt)),up=tg.length&&lp?tg.reduce((s,v)=>s+v,0)/tg.length/lp-1:null;
  if(mv!=null&&mv<.05)sc*=1.15;else if(mv!=null&&mv>.25)sc*=.75;
  return{t,sig:sig.sort((a,b)=>b._v-a._v),sc,nb:bull.length,nbear:sig.filter(r=>(DIR[r.code]||0)<0).length,mv,up,strong:sig.some(r=>r.code==="SB")}}).filter(x=>x.sc>0);
 const q=kq.toUpperCase();
 if(kflags.has("early"))rows=rows.filter(x=>x.mv==null||x.mv<.05);
 if(kflags.has("multi"))rows=rows.filter(x=>x.nb>=2);
 if(kflags.has("strong"))rows=rows.filter(x=>x.strong);
 if(q)rows=rows.filter(x=>x.t.includes(q)||nm(x.t).toUpperCase().includes(q)||x.sig.some(r=>r.a.toUpperCase().includes(q)));
 rows.sort((a,b)=>b.sc-a.sc);const mxs=rows.length?rows[0].sc:1;
 const card=x=>`<div class="card"><div class="top"><div class="sc ${x.nb>=2?"Hot":"Radar"}" data-tip="${esc("Kansscore: som van de signalen van top-analisten (Strong Buy 2, Buy 1, upgrade +1, start dekking +0,5, koersdoel ↑ +0,3; Sell telt negatief), gewogen naar de score van de analist en hoe recent. Extra als de koers nog niet gestegen is.")}">${Math.round(x.sc/mxs*100)}</div>
  <div style="flex:1;min-width:0"><div class="tk">${esc(x.t)} <span class="nm" style="display:inline">${esc(nm(x.t).slice(0,34))}</span></div>
  <div class="meta"><span><b>${x.nb}</b> top-analist${x.nb===1?"":"en"} positief${x.nbear?` · <b class="neg">${x.nbear}</b> negatief`:""}</span>
  ${x.mv!=null?`<span data-tip="Koers nu t.o.v. de koers bij het eerste positieve signaal in deze periode">koers sinds 1e signaal <b class="${cls(x.mv)}">${pct1(x.mv)}</b>${x.mv<.05?" · 🟢 nog vroeg":""}</span>`:""}
  ${x.up!=null?`<span>gem. upside naar doel <b class="${cls(x.up)}">${pct1(x.up)}</b></span>`:""}${A.last[x.t]?`<span>koers <b>$${fmtN(A.last[x.t])}</b></span>`:""}</div></div>
  <div class="spk">${spark(x.t,x.sig)}</div></div>
  <table class="t">${x.sig.map(r=>{const l=findL(r.a);return`<tr class="${STRONG.has(r.code)?"strongrow":""}"><td><a href="#" onclick="sel=${esc(JSON.stringify(r.a))};selT='${esc(x.t)}';tab='ana';draw();scrollTo(0,0);return false">${esc(r.a)}</a>${RANK[r.a]?` <span class="src">#${RANK[r.a]}</span>`:""}<br><span class="src">${esc(r.f)}${l&&l.score!=null?" · score "+l.score:""}${l&&pfOk(l)?` · 💰 ${pct1(l.pf.annx)}/jr`:""}</span></td>
  <td>${rbadge(r.code)}<br><span class="src">${esc(r.d)}${ACT[r.act]&&r.act!=="main"?" · "+esc(ACT[r.act]):""}</span></td>
  <td>${r.pt?`🎯 $${fmtP(r.pta||r.pt)}${A.last[x.t]?`<br><span class="src">upside nu ${pct1((r.pta||r.pt)/A.last[x.t]-1)}</span>`:""}`:"–"}</td>
  <td>${r.u?`<a href="${esc(r.u)}" target="_blank" rel="noopener">bron</a>`:""}</td></tr>`}).join("")}</table></div>`;
 return`<div class="card"><b>🚀 Vroege koopsignalen van de beste analisten</b>
 <div class="src" style="margin-top:4px">Aandelen waar de <b>${names.length}</b> beste analisten (top op score + je vastgepinde) recent positief over zijn: upgrades, Strong Buys, nieuwe dekking met Buy, verhoogde koersdoelen. 🟢 = de koers is sinds het eerste signaal nog niet gestegen (&lt; 5%). Klik een naam voor de analist. Push bij een nieuwe call van een top-analist en bij een cluster (2+ top-analisten op hetzelfde aandeel binnen 14 dagen).</div></div>
 <div class="filters"><input id="kq" placeholder="Ticker of analist…" value="${esc(kq)}" oninput="keepFocus('kq',v=>kq=v,this.value,this)">
 ${[7,30,90].map(d=>`<span class="chip ${kdays===d?"on":""}" onclick="kdays=${d};draw()">${d} dagen</span>`).join("")}</div>
 <div class="filters">${[["early","🟢 Nog niet gestegen"],["multi","👥 2+ top-analisten"],["strong","⚡ Met Strong Buy"]].map(([k,v])=>`<span class="chip ${kflags.has(k)?"on":""}" onclick="kflags.has('${k}')?kflags.delete('${k}'):kflags.add('${k}');draw()">${v}</span>`).join("")}</div>
 ${rows.slice(0,60).map(card).join("")||`<div class="empty">Geen positieve signalen van top-analisten in de laatste ${kdays} dagen${kflags.size?" met deze filters":""}.${names.length?"":" Er zijn nog geen analisten met genoeg gemeten ratings: dit vult zich na enkele runs."}</div>`}
 <div class="src">${rows.length>60?`60 van ${rows.length} getoond. `:""}Geen beleggingsadvies: analisten zitten er ook vaak naast. Kijk naar de track record (tab 🏆) en lees de bron.</div>`}
function jump(t){tab="more";sub="radar";$("#q").value=t;draw()}
function draw(){document.querySelectorAll("#tabs button").forEach(b=>b.classList.toggle("on",b.dataset.t===tab));
 document.querySelectorAll("#sub button").forEach(b=>b.classList.toggle("on",b.dataset.s===sub));
 $("#sub").style.display=tab==="more"?"flex":"none";
 $("#tabs [data-t=more]").textContent=tab==="more"?"🎯 Radar & meer ▾":"🎯 Radar & meer ▸";
 $("#flt").style.display=(tab==="more"&&(sub==="radar"||sub==="cal"))?"flex":"none";
 tip.style.display="none";
 const v=tab==="ana"?anaView():tab==="kans"?kansView():tab==="rat"?ratView():tab==="stk"?stkView():tab==="pin"?pinView():({radar,cal,alerts,watch,info,gurus,ins,pol,med,res})[sub]();
 $("#out").innerHTML=v+`<div class="foot">Bijgewerkt ${esc(D.generated.replace("T"," "))} UTC · geen beleggingsadvies</div>`}
$("#gen").textContent=(D.ana?(D.ana.leaders||[]).filter(l=>l.fol).length+" analisten · "+((D.ana.info||{}).total||0)+" ratings · ":"")+D.rows.filter(r=>r.tier==="Hot").length+" hot";
$("#tabs").onclick=e=>{const t=e.target.dataset.t;if(t){if(t==="ana")sel=null;tab=t;draw();scrollTo(0,0)}};
$("#sub").onclick=e=>{if(e.target.dataset.s){sub=e.target.dataset.s;draw()}};
$("#flt").onclick=e=>{const g=e.target.dataset.g,f=e.target.dataset.f;if(!g&&!f)return;const s=g?groups:flags,k=g||f;s.has(k)?s.delete(k):s.add(k);e.target.classList.toggle("on");draw()};
$("#q").oninput=draw;draw();
</script></body></html>"""
