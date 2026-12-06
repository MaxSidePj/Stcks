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
            "track": extra.get("track") or {"summary": [], "signals": []}}
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str).replace("</", "<\\/")
    return HTML.replace("__DATA__", blob)


HTML = r"""<!doctype html>
<html lang="nl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0b0f17"><title>Catalyst Radar</title>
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
</style></head><body>
<header><h1>🎯 Catalyst Radar<span id="gen"></span></h1>
<nav id="tabs"><button data-t="radar" class="on">Radar</button><button data-t="cal">Kalender</button><button data-t="alerts">Alerts</button><button data-t="watch">Watchlist</button><button data-t="ins">Insiders</button><button data-t="pol">Politici</button><button data-t="gurus">Beleggers</button><button data-t="med">Media</button><button data-t="res">Resultaten</button><button data-t="info">Uitleg</button></nav>
<div class="filters" id="flt"><input id="q" placeholder="Zoek ticker, naam, ziekte…">
<span class="chip" data-g="FDA">FDA</span><span class="chip" data-g="Studie">Studies</span><span class="chip" data-g="M&A">M&amp;A</span><span class="chip" data-g="EU">EU</span>
<span class="chip" data-f="small">&lt; $2B</span><span class="chip" data-f="soon">≤ 90 dagen</span><span class="chip" data-f="cool">Nog niet gestegen</span></div>
</header><main id="out"></main>
<script>
const D=__DATA__;
const $=s=>document.querySelector(s), today=new Date(D.today);
let tab="radar", groups=new Set(), flags=new Set();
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
function info(){const s=D.stats;return `<div class="card"><h3 style="margin-top:0">Wat doet de radar?</h3>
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
function jump(t){tab="radar";$("#q").value=t;draw()}
function draw(){document.querySelectorAll("#tabs button").forEach(b=>b.classList.toggle("on",b.dataset.t===tab));
 $("#flt").style.display=(tab==="radar"||tab==="cal")?"flex":"none";
 $("#out").innerHTML=({radar,cal,alerts,watch,info,gurus,ins,pol,med,res})[tab]()+`<div class="foot">Bijgewerkt ${esc(D.generated.replace("T"," "))} UTC · geen beleggingsadvies</div>`}
$("#gen").textContent=D.rows.filter(r=>r.tier==="Hot").length+" hot · "+D.rows.filter(r=>r.c.length).length+" op de radar";
$("#tabs").onclick=e=>{if(e.target.dataset.t){tab=e.target.dataset.t;draw()}};
$("#flt").onclick=e=>{const g=e.target.dataset.g,f=e.target.dataset.f;if(!g&&!f)return;const s=g?groups:flags,k=g||f;s.has(k)?s.delete(k):s.add(k);e.target.classList.toggle("on");draw()};
$("#q").oninput=draw;draw();
</script></body></html>"""
