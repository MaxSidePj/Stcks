"""ClinicalTrials.gov: industry-sponsored phase 3 trials whose primary completion is (almost) reached.

Topline data usually follows primary completion within ~1-4 months, so these are
readouts the market can see coming only if it looks.
"""
from __future__ import annotations

import urllib.parse
from datetime import date, timedelta

import cache
from radar import net, sec

FIELDS = "NCTId,BriefTitle,LeadSponsorName,PrimaryCompletionDate,Condition,Phase,EnrollmentCount,OverallStatus,InterventionName"


def _fetch(today: date, back_days: int, ahead_days: int, max_pages: int) -> list[dict]:
    lo, hi = today - timedelta(days=back_days), today + timedelta(days=ahead_days)
    studies, token = [], None
    for _ in range(max_pages):
        params = {
            "filter.advanced": f"AREA[Phase]PHASE3 AND AREA[LeadSponsorClass]INDUSTRY AND "
                               f"AREA[PrimaryCompletionDate]RANGE[{lo.isoformat()},{hi.isoformat()}]",
            "filter.overallStatus": "ACTIVE_NOT_RECRUITING|COMPLETED|ENROLLING_BY_INVITATION",
            "fields": FIELDS, "pageSize": 1000,
        }
        if token:
            params["pageToken"] = token
        data = net.get_json("https://clinicaltrials.gov/api/v2/studies?" + urllib.parse.urlencode(params))
        studies += data.get("studies", [])
        token = data.get("nextPageToken")
        if not token:
            break
    return studies


def _pdate(s: str) -> date | None:
    try:
        return date.fromisoformat(s) if len(s) == 10 else date.fromisoformat(s + "-15")
    except ValueError:
        return None


def scan(cfg: dict, today: date, names: dict[str, dict], log) -> list[dict]:
    try:
        studies = cache.get(f"radar:ctgov:{today.isoformat()}", 20,
                            lambda: _fetch(today, cfg["trials_back_days"], cfg["trials_ahead_days"], 5))
    except Exception as ex:
        log(f"ClinicalTrials.gov unavailable: {ex}")
        return []
    out = []
    for st in studies:
        p = st.get("protocolSection", {})
        sponsor = p.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {}).get("name", "")
        co = names.get(sec.norm_name(sponsor)) or names.get(sec.norm_name(sponsor, keep_sector_words=True))
        if not co:
            continue  # private / not SEC-listed sponsor
        status = p.get("statusModule", {})
        pcd = _pdate(status.get("primaryCompletionDateStruct", {}).get("date", ""))
        if not pcd:
            continue
        start, end = max(today, pcd + timedelta(days=14)), pcd + timedelta(days=130)
        if end < today:
            continue
        ident = p.get("identificationModule", {})
        cond = ", ".join(p.get("conditionsModule", {}).get("conditions", [])[:2])
        drugs = ", ".join(i.get("name", "") for i in p.get("armsInterventionsModule", {}).get("interventions", [])[:2])
        n = p.get("designModule", {}).get("enrollmentInfo", {}).get("count")
        nct = ident.get("nctId")
        out.append({
            "ticker": co["ticker"], "cik": co["cik"], "name": co["name"], "kind": "trial",
            "window": {"start": start.isoformat(), "end": end.isoformat(), "exact": False,
                       "text": f"primary completion {pcd.isoformat()} ({status.get('overallStatus', '').lower().replace('_', ' ')})"},
            "evidence": f"{ident.get('briefTitle', '')} — {drugs} in {cond}" + (f" (n={n})" if n else ""),
            "source": "ClinicalTrials.gov", "url": f"https://clinicaltrials.gov/study/{nct}", "seen": pcd.isoformat(),
            "trial": {"nct": nct, "condition": cond, "drug": drugs, "n": n},
        })
    return out
