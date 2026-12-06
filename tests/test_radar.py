"""Offline tests for the Catalyst Radar parsing and scoring (run: python -m unittest discover tests)."""
import unittest
from datetime import date

from radar import catalysts, dates, gurus, score, sec

TODAY = date(2026, 12, 6)


def win(text):
    return [(w["start"], w["end"]) for w in dates.windows(text, TODAY)]


class Dates(unittest.TestCase):
    def test_exact_pdufa(self):
        s = "On November 30, 2026, the FDA set a PDUFA target action date of September 17, 2027."
        self.assertEqual(win(s), [("2027-09-17", "2027-09-17")])  # past date dropped

    def test_quarters_halves(self):
        self.assertEqual(win("topline data expected in the first quarter of 2027"), [("2027-01-01", "2027-03-31")])
        self.assertEqual(win("data anticipated in Q3 2027"), [("2027-07-01", "2027-09-30")])
        self.assertEqual(win("readout in 2Q27"), [("2027-04-01", "2027-06-30")])
        self.assertEqual(win("results in the second half of 2027"), [("2027-07-01", "2027-12-31")])
        self.assertEqual(win("expected 1H 2027"), [("2027-01-01", "2027-06-30")])
        self.assertEqual(win("on track for mid-2027"), [("2027-05-01", "2027-08-31")])
        self.assertEqual(win("by year-end 2026"), [("2026-09-01", "2026-12-31")])

    def test_ignores_past_and_vague(self):
        self.assertEqual(win("reported topline data in October 2025"), [])
        self.assertEqual(win("cash runway into 2028"), [])

    def test_european_day_first(self):
        self.assertEqual(win("decision expected 15 March 2027"), [("2027-03-15", "2027-03-15")])


class Names(unittest.TestCase):
    def test_norm(self):
        self.assertEqual(sec.norm_name("argenx SE"), "argenx")
        self.assertEqual(sec.norm_name("VERTEX PHARMACEUTICALS INC / MA"), "vertex")
        self.assertEqual(sec.norm_name("Vertex Pharmaceuticals Incorporated", keep_sector_words=True), "vertex pharmaceuticals")


HIT = {"ticker": "GOSS", "cik": 1, "name": "Gossamer Bio", "form": "8-K", "filed": "2026-11-30", "url": "u"}


class Catalysts(unittest.TestCase):
    def test_pdufa_sentence(self):
        out = catalysts.from_sentences("fda", ["The FDA has set a PDUFA target action date of September 17, 2027."],
                                       HIT, TODAY, True, 450)
        self.assertEqual(out[0]["window"]["start"], "2027-09-17")

    def test_readout_needs_future_language(self):
        s = ["The Company reported topline data from the Phase 3 trial in December 2026 showing benefit."]
        self.assertEqual(catalysts.from_sentences("readout", s, HIT, TODAY, True, 450), [])
        s = ["Topline data from the Phase 3 trial are expected in the first half of 2027."]
        self.assertEqual(len(catalysts.from_sentences("readout", s, HIT, TODAY, True, 450)), 1)

    def test_already_approved_is_dropped(self):
        s = ["The FDA approved a supplemental New Drug Application for IBTROZI, four months ahead of the "
             "January 4, 2027, target action date."]
        self.assertEqual(catalysts.from_sentences("fda", s, HIT, TODAY, True, 450, r"target action date"), [])

    def test_date_nearest_keyword_in_slide_text(self):
        s = ["Phase 2 Studies Expected to Initiate by Mid-2027 " + "x " * 150 +
             "Pitolisant GR NDA Under FDA Review, PDUFA Date April 1, 2027; launch prep " + "y " * 150 + "data in Q4 2027"]
        out = catalysts.from_sentences("fda", s, HIT, TODAY, True, 450, r"PDUFA")
        self.assertEqual(out[0]["window"]["start"], "2027-04-01")
        self.assertLess(len(out[0]["evidence"]), 520)

    def test_boilerplate_and_distress_are_ignored(self):
        s = ["Forward-looking statements include risks related to our review of strategic alternatives."]
        self.assertEqual(catalysts.from_sentences("ma", s, HIT, TODAY, False, 450, r"strategic alternatives"), [])
        s = ["Following the suspension of clinical activities, the Board is evaluating strategic alternatives."]
        self.assertEqual(catalysts.from_sentences("ma", s, HIT, TODAY, False, 450, r"strategic alternatives"), [])
        s = ["The Board has initiated a review of strategic alternatives, including a potential sale of the Company."]
        self.assertEqual(len(catalysts.from_sentences("ma", s, HIT, TODAY, False, 450, r"strategic alternatives")), 1)

    def test_exhibit_header_stripped(self):
        s = ["EX-99.1 2 tmb-ex99d1.htm EX-99.1 Exhibit 99.1 Acme Announces PDUFA target action date of March 31, 2027."]
        out = catalysts.from_sentences("fda", s, HIT, TODAY, True, 450, r"PDUFA")
        self.assertTrue(out[0]["evidence"].startswith("Acme Announces"))
        s = ["99.1 2 pressrelease-q3.htm EX-99.1 Document Exhibit 99.1 Acme Reports topline data expected in Q1 2027."]
        out = catalysts.from_sentences("readout", s, HIT, TODAY, True, 450, r"top-?line")
        self.assertTrue(out[0]["evidence"].startswith("Acme Reports"))

    def test_signed_deal_is_not_a_catalyst(self):
        s = ["The Board reviewed strategic alternatives.", "The Company entered into a definitive merger agreement."]
        self.assertEqual(catalysts.from_sentences("ma", s, HIT, TODAY, False, 450), [])


class Scoring(unittest.TestCase):
    def cand(self, **kw):
        c = {"ticker": "X", "name": "X", "catalysts": [{"kind": "fda", "source": "SEC 8-K", "evidence": "e", "url": "u",
             "seen": "2026-11-30", "window": {"start": "2027-02-01", "end": "2027-02-01", "exact": True, "text": "x"}}]}
        c.update(kw)
        return score.score(c, TODAY)

    def test_small_quiet_beats_large_runup(self):
        quiet = self.cand(mcap=8e8, px={"r3m": 0.02}, news={"n30": 3, "neg": 0})
        loud = self.cand(mcap=2e11, px={"r3m": 0.9}, news={"n30": 90, "neg": 0})
        self.assertGreater(quiet["score"], 70)
        self.assertLess(loud["score"], 30)
        self.assertTrue(any("Binair" in r for r in quiet["risks"]))


class Holders(unittest.TestCase):
    def test_events(self):
        rows = [  # newest first
            {"name": "RA Capital Management", "pct": 9.1, "filer": "1", "form": "SCHEDULE 13G/A", "date": "2026-11-20"},
            {"name": "Vanguard Group", "pct": 8.0, "filer": "2", "form": "SCHEDULE 13G/A", "date": "2026-11-10"},
            {"name": "Elliott", "pct": 6.2, "filer": "3", "form": "SCHEDULE 13D", "date": "2026-10-01"},
            {"name": "Baker Bros", "pct": 3.1, "filer": "4", "form": "SCHEDULE 13G/A", "date": "2026-09-01"},
            {"name": "RA Capital Management", "pct": 5.4, "filer": "1", "form": "SCHEDULE 13G", "date": "2026-05-01"},
            {"name": "Vanguard Group", "pct": 7.9, "filer": "2", "form": "SCHEDULE 13G/A", "date": "2026-02-01"},
        ]
        ev = {e["name"]: e for e in sec.holder_events(rows, "2026-08-08")}
        self.assertEqual(ev["RA Capital Management"]["kind"], "up")
        self.assertTrue(ev["RA Capital Management"]["specialist"])
        self.assertNotIn("Vanguard Group", ev)            # +0.1pt = routine re-filing
        self.assertTrue(ev["Elliott"]["activist"])
        self.assertEqual(ev["Baker Bros"]["kind"], "exit")
        c = {"ticker": "X", "name": "X", "holders": {"events": list(ev.values())},
             "catalysts": [{"kind": "fda", "source": "SEC 8-K", "evidence": "e", "url": "u", "seen": "2026-11-30",
                            "window": {"start": "2027-02-01", "end": "2027-02-01", "exact": True, "text": "x"}}]}
        res = score.score(c, TODAY)
        self.assertEqual(res["parts"]["holders"], 10)     # 8 activist + 6 specialist - 3 exit, capped at 10
        self.assertTrue(any("bouwt af" in r for r in res["risks"]))

    def test_individual_13d_and_index_funds(self):
        rows = [{"name": "Founder CEO", "pct": 6.0, "filer": "9", "form": "SCHEDULE 13D", "date": "2026-11-01", "person": "IN"},
                {"name": "BlackRock, Inc.", "pct": 7.0, "filer": "8", "form": "SCHEDULE 13G", "date": "2026-11-02"}]
        ev = sec.holder_events(rows, "2026-08-08")
        self.assertFalse(ev[0]["activist"])
        c = {"ticker": "X", "name": "X", "holders": {"events": ev},
             "catalysts": [{"kind": "fda", "source": "SEC 8-K", "evidence": "e", "url": "u", "seen": "2026-11-30",
                            "window": {"start": "2027-02-01", "end": "2027-02-01", "exact": True, "text": "x"}}]}
        self.assertEqual(score.score(c, TODAY)["parts"]["holders"], 3)  # founder +3, BlackRock 0


class Gurus(unittest.TestCase):
    def test_compare_quarters(self):
        P = lambda n, sh, v, pc="": {"name": n, "cusip": n, "cls": "COM", "pc": pc, "shares": sh, "value": v}  # noqa: E731
        prev = {"A|": P("A", 100, 1e6), "B|": P("B", 100, 1e6), "C|": P("C", 100, 1e6), "D|": P("D", 100, 1e6)}
        cur = {"A|": P("A", 150, 2e6), "B|": P("B", 100, 1e6), "C|": P("C", 50, 5e5), "E|": P("E", 10, 5e5)}
        ch = {p["name"]: p["change"] for p in gurus.compare(cur, prev)}
        self.assertEqual(ch, {"A": "added", "B": "held", "C": "reduced", "D": "sold", "E": "new"})

    def test_score(self):
        c = {"ticker": "X", "name": "X", "gurus": [{"guru": "Stan Druckenmiller (Duquesne)", "period": "2026-09-30",
             "change": "new", "weight": 0.031, "value": 1e8, "pc": "", "chg_pct": None}],
             "catalysts": [{"kind": "fda", "source": "SEC 8-K", "evidence": "e", "url": "u", "seen": "2026-11-30",
                            "window": {"start": "2027-02-01", "end": "2027-02-01", "exact": True, "text": "x"}}]}
        res = score.score(c, TODAY)
        self.assertEqual(res["parts"]["gurus"], 6)
        self.assertIn("Stan Druckenmiller: nieuwe positie in Q3 2026, 3.1% van portefeuille", res["why"])


if __name__ == "__main__":
    unittest.main()
