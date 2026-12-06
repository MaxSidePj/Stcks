"""Offline tests for the extra signal sources: insiders, politicians, fundamentals, media, track record."""
import unittest
from datetime import date
from pathlib import Path

from radar import fundamentals, insiders, media, politicians, score, track

FIX = Path(__file__).parent / "fixtures"
TODAY = date(2026, 12, 6)
CAT = [{"kind": "fda", "source": "SEC 8-K", "evidence": "e", "url": "u", "seen": "2026-11-30",
        "window": {"start": "2027-02-01", "end": "2027-02-01", "exact": True, "text": "x"}}]


class Insiders(unittest.TestCase):
    def test_parse_and_combine(self):
        cl = insiders.parse_table((FIX / "openinsider_cluster.html").read_text(encoding="utf-8"))
        ceo = insiders.parse_table((FIX / "openinsider_screener.html").read_text(encoding="utf-8"))
        self.assertEqual(len(cl), 4)
        self.assertEqual(cl[0]["Ticker"], "FUN")
        self.assertIn("Insider Name", ceo[0])
        sig = insiders.combine(cl, ceo)
        fun = sig["FUN"]
        self.assertTrue(fun["cluster"])
        self.assertEqual(fun["insiders"], 3)
        self.assertAlmostEqual(fun["value"], 40_872_770)
        self.assertEqual(fun["delta_own"], 72)
        self.assertEqual(insiders.strength(fun), 7)   # 3 insiders + $40M + stake +72%
        first_ceo = ceo[0]["Ticker"]
        self.assertTrue(sig[first_ceo].get("ceo"))

    def test_strength(self):
        weak = {"insiders": 1, "value": 30_000, "delta_own": 1}
        strong = {"insiders": 4, "value": 2e6, "delta_own": 25, "ceo": True}
        self.assertEqual(insiders.strength(weak), 0)
        self.assertEqual(insiders.strength(strong), 10)


class Politicians(unittest.TestCase):
    def test_parse_ptr(self):
        txs = politicians.parse_ptr((FIX / "ptr_sample.txt").read_text(encoding="utf-8"))
        by = {(t["ticker"], t["type"], t["amount"]) for t in txs}
        self.assertIn(("LLY", "buy", "$1,001 - $15,000"), by)
        self.assertIn(("PEP", "buy", "$15,001 - $50,000"), by)
        lyb = next(t for t in txs if t["ticker"] == "LYB")
        self.assertTrue(lyb["partial"])
        self.assertEqual(lyb["type"], "sell")
        self.assertEqual(lyb["owner"], "SP")
        self.assertEqual(lyb["traded"], "2026-11-24")
        self.assertIn("LyondellBasell", lyb["asset"])

    def test_amounts_and_index(self):
        self.assertEqual(politicians.amount_mid("$1,001 - $15,000"), 8000.5)
        self.assertEqual(politicians.amount_mid("Over $1,000,000"), 1_500_000)
        trades = [{"ticker": "X", "member": "A", "type": "buy", "mid": 10, "traded": "2026-11-01"},
                  {"ticker": "X", "member": "B", "type": "buy", "mid": 10, "traded": "2026-11-02"},
                  {"ticker": "X", "member": "C", "type": "sell", "mid": 10, "traded": "2026-11-03"}]
        e = politicians.by_ticker(trades)["X"]
        self.assertEqual(e["buyers"], ["A", "B"])
        self.assertEqual(e["sellers"], ["C"])
        self.assertEqual(len(politicians.followed([{"member": "Nancy Pelosi"}, {"member": "X Y"}], ["pelosi"])), 1)


def fact(start, end, val, form="10-Q", filed="2026-01-01"):
    return {"start": start, "end": end, "val": val, "form": form, "filed": filed}


class Fundamentals(unittest.TestCase):
    def test_quarters_from_ytd(self):
        # cash-flow style: only year-to-date figures (3M, 6M, 9M, 12M) from the fiscal year start
        facts = [fact("2026-01-01", "2026-03-31", 10), fact("2026-01-01", "2026-06-30", 25),
                 fact("2026-01-01", "2026-09-30", 45), fact("2026-01-01", "2026-12-31", 70, "10-K")]
        q = fundamentals.quarters(facts)
        self.assertEqual(list(q.values()), [10, 15, 20, 25])
        self.assertEqual(fundamentals.annual(facts), {"2026-12-31": 70})

    def test_summary_and_points(self):
        rev = []
        for y, vals in ((2025, (100, 100, 100, 100)), (2026, (120, 130, 150, 0))):
            ends = (f"{y}-03-31", f"{y}-06-30", f"{y}-09-30", f"{y}-12-31")
            starts = (f"{y}-01-01", f"{y}-04-01", f"{y}-07-01", f"{y}-10-01")
            for s, e, v in zip(starts, ends, vals):
                if v:
                    rev.append(fact(s, e, v))
        ni = [fact(f["start"], f["end"], -5 if f["end"] < "2026-01-01" else 8) for f in rev]
        sh = [fact(f["start"], f["end"], 100 if f["end"] < "2026-01-01" else 120) for f in rev]
        js = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": rev}}, "NetIncomeLoss": {"units": {"USD": ni}},
                                    "WeightedAverageNumberOfDilutedSharesOutstanding": {"units": {"shares": sh}}}}}
        f = fundamentals.summarize(js)
        self.assertAlmostEqual(f["rev_yoy"], 0.5)
        self.assertAlmostEqual(f["rev_yoy_prev"], 0.3)
        self.assertAlmostEqual(f["dilution"], 0.2)
        f["last_q"] = date.today().isoformat()       # keep it "recent" for points()
        f["turned_profitable"] = True
        p, why, risks = fundamentals.points(f)
        self.assertTrue(any("versnelt" in w for w in why))
        self.assertTrue(any("Verwatering" in r for r in risks))
        self.assertEqual(p, 4 + 3 + 3 - 4)


class Media(unittest.TestCase):
    TMAP = {"NVDA": {}, "ARGX": {}, "GS": {}}

    def test_mentions(self):
        m = media.mentions("Is dit het moment om NVIDIA te kopen? Ook $ARGX en (NASDAQ: GS) besproken", self.TMAP, {})
        self.assertEqual(m, {"NVDA", "ARGX", "GS"})
        self.assertEqual(media.mentions("De CEO zegt: AI en de FED", self.TMAP, {}), set())

    def test_clean_drops_footer(self):
        txt = "Nvidia kwartaalcijfers besproken.\nListen on Apple Podcasts and Spotify\nFollow us on Facebook"
        self.assertEqual(media.mentions(media.clean(txt), {}, {}), {"NVDA"})


class Track(unittest.TestCase):
    def test_record_dedupe_and_freeze(self):
        data = {"signals": []}
        self.assertTrue(track.record(data, "insider", "X", 10.0, 100.0, date(2026, 1, 1)))
        self.assertFalse(track.record(data, "insider", "X", 11.0, 100.0, date(2026, 1, 10)))   # within 30 days
        track.update(data, {"X": 12.0}, 105.0, date(2026, 2, 5))                             # 35 days later
        s = data["signals"][0]
        self.assertAlmostEqual(s["r1m"], 0.2)
        self.assertAlmostEqual(s["xr1m"], 0.15)
        self.assertNotIn("r3m", s)
        track.update(data, {"X": 9.0}, 105.0, date(2026, 2, 10))
        self.assertAlmostEqual(s["r1m"], 0.2)                                                 # frozen
        self.assertAlmostEqual(s["xnow"], -0.15)
        row = next(r for r in track.summary(data) if r["kind"] == "insider")
        self.assertEqual(row["r1m"]["n"], 1)
        self.assertEqual(row["r1m"]["hit"], 1.0)


class Scoring(unittest.TestCase):
    def test_new_parts_on_radar(self):
        c = {"ticker": "X", "name": "X", "catalysts": [dict(CAT[0])],
             "oi": {"strength": 9, "insiders": 3, "value": 1.2e6, "date": "2026-12-01", "ceo": True},
             "pol": {"buyers": ["A", "B"], "sellers": []},
             "media": {"n": 7, "sources": ["CNBC", "YT", "Pod"]}}
        res = score.score(c, TODAY)
        self.assertEqual(res["parts"]["insiders"], 12)
        self.assertEqual(res["parts"]["politicians"], 6)
        self.assertEqual(res["parts"]["hype"], -4)
        self.assertTrue(any("Cluster buy" in w for w in res["why"]))

    def test_display_only_guru_not_scored(self):
        c = {"ticker": "X", "name": "X", "catalysts": [dict(CAT[0])],
             "gurus": [{"guru": "Goldman Sachs", "period": "2026-09-30", "change": "new", "weight": 0.05,
                        "value": 1e9, "pc": "", "chg_pct": None, "score": False}]}
        self.assertEqual(score.score(c, TODAY)["parts"]["gurus"], 0)

    def test_insider_score(self):
        base = {"ticker": "X", "name": "X", "px": {"r3m": -0.2}, "mcap": 1e9, "fund": {}, "gurus": [], "pol": None,
                "media": None}
        strong = score.insider_score({**base, "oi": {"strength": 10, "insiders": 4, "value": 2e6, "date": "2026-12-01",
                                                     "delta_own": 30, "ceo": True}})
        weak = score.insider_score({**base, "px": {"r3m": 0.9}, "mcap": 5e11,
                                    "oi": {"strength": 2, "insiders": 1, "value": 120_000, "date": "2026-12-01",
                                           "delta_own": 1}})
        self.assertGreaterEqual(strong["score"], 75)
        self.assertLess(weak["score"], 30)


if __name__ == "__main__":
    unittest.main()
