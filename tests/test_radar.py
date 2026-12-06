"""Offline tests for the Catalyst Radar parsing and scoring (run: python -m unittest discover tests)."""
import unittest
from datetime import date

from radar import catalysts, dates, score, sec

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


if __name__ == "__main__":
    unittest.main()
