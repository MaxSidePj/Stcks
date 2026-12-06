"""Optional: Claude reads the evidence for the top candidates and writes a short thesis.

Only runs when ANTHROPIC_API_KEY is set and the `anthropic` package is installed.
Results are cached per candidate until its evidence changes (or after 24h), so a
run every two hours does not re-analyse unchanged candidates.
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Literal

import cache

MODEL = "claude-opus-5-5"
SYSTEM = (
    "Je bent een nuchtere biotech- en event-driven aandelenanalist. Je krijgt per bedrijf de gevonden "
    "catalysts (met letterlijke zinnen uit SEC-filings, ClinicalTrials.gov of headlines), koersgedrag en "
    "recente headlines. Beoordeel of er een concreet, nog niet ingeprijsd koersmoment aankomt. Wees kritisch: "
    "markeer het als het event al gebeurd lijkt, als de datum uit oude/boilerplate tekst komt, als het bedrijf "
    "te groot is om op één event te bewegen, of als het een routinematige studie is. Schrijf in het Nederlands, "
    "kort en concreet. Dit is research-input, geen beleggingsadvies."
)


def available() -> bool:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return False
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


def _payload(c: dict) -> dict:
    return {
        "ticker": c["ticker"], "naam": c["name"], "marktkapitalisatie_usd": c.get("mcap"),
        "catalysts": [{"type": k["kind"], "datumvenster": k.get("window"), "bron": k["source"], "bewijs": k["evidence"],
                       "gezien": k.get("seen")} for k in c["catalysts"][:5]],
        "koers": {k: v for k, v in (c.get("px") or {}).items() if k != "spark"},
        "headlines_30d": [f"{i['date']} · {i['title']}" for i in (c.get("news") or {}).get("items", [])[:10]],
        "insider_aankopen_usd_90d": (c.get("insiders") or {}).get("value"),
        "grote_aandeelhouders_120d": (c.get("holders") or {}).get("events", []),
        "bekende_beleggers_13f": c.get("gurus") or [],
        "cijfers": {k: v for k, v in (c.get("fund") or {}).items() if k != "rev_quarters"},
        "insider_aankopen_marktbreed": c.get("oi"),
        "politici": c.get("pol"),
        "media_vermeldingen": c.get("media"),
    }


def analyse(cands: list[dict], log) -> None:
    if not cands or not available():
        return
    import anthropic
    from pydantic import BaseModel, Field

    class Verdict(BaseModel):
        thesis: str = Field(description="2-3 zinnen: wat is het event, waarom kan het de koers fors bewegen")
        ingeprijsd: Literal["laag", "gemiddeld", "hoog"]
        upside: str = Field(description="1 zin: realistisch positief scenario")
        grootste_risico: str = Field(description="1 zin")
        event_al_gebeurd: bool
        overtuiging: int = Field(ge=1, le=5, description="1 = ruis, 5 = sterk asymmetrische kans")

    client = anthropic.Anthropic()
    for c in cands:
        payload = _payload(c)
        key = hashlib.sha1(json.dumps({k: payload[k] for k in ("ticker", "catalysts")}, sort_keys=True,
                                      default=str).encode()).hexdigest()

        def ask():
            resp = client.beta.messages.parse(
                model=MODEL, max_tokens=16000, system=SYSTEM,
                output_config={"effort": "high"},
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                messages=[{"role": "user", "content": json.dumps(payload, ensure_ascii=False, default=str)}],
                output_format=Verdict,
            )
            if resp.stop_reason == "refusal" or resp.parsed_output is None:
                raise RuntimeError(f"no verdict ({resp.stop_reason})")
            return resp.parsed_output.model_dump()
        try:
            c["ai"] = cache.get(f"radar:llm:{key}", 24, ask)
        except anthropic.RateLimitError:
            log("Claude rate limit reached; remaining candidates without AI-thesis this run.")
            return
        except anthropic.APIStatusError as ex:
            log(f"Claude analysis {c['ticker']} failed: {ex.status_code} {ex.message}")
        except anthropic.APIConnectionError:
            log("Claude API unreachable this run.")
            return
        except Exception as ex:
            log(f"Claude analysis {c['ticker']} failed: {ex}")
