"""Offline tests for the analyst ratings tracker (run: python -m unittest discover tests)."""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from radar import analysts, sec

TODAY = date(2026, 12, 7)
TMAP = {t: {"cik": i, "name": n, "ticker": t} for i, (t, n) in enumerate([
    ("DELL", "DELL TECHNOLOGIES INC."), ("AGYS", "AGILYSYS INC"), ("AMD", "ADVANCED MICRO DEVICES INC"),
    ("NVDA", "NVIDIA CORP"), ("GLW", "CORNING INC /NY"), ("BBY", "BEST BUY CO INC"),
    ("BHE", "BENCHMARK ELECTRONICS INC"), ("C", "CITIGROUP INC"), ("HPE", "Hewlett Packard Enterprise Co")])}


CFG = {**analysts.DEFAULTS}


def matcher():
    return analysts.Matcher(TMAP, sec.name_index(TMAP), analysts.DEFAULT_ANALYSTS)


class Grades(unittest.TestCase):
    def test_codes(self):
        g = analysts.grade_code
        self.assertEqual([g("Overweight"), g("Market Perform"), g("Strong-Buy"), g("Underperform"), g("Equal-Weight"),
                          g("Sector Outperform"), g("Neutral"), g("Strong Sell"), g("")],
                         ["B", "H", "SB", "S", "H", "B", "H", "SS", None])


class Headlines(unittest.TestCase):
    def r(self, title):
        return matcher().parse(title)["rating"]

    def test_upgrade_with_previous(self):
        for t in ("Citi upgrades Dell to Buy from Neutral", "Dell upgraded to Buy from Neutral at Citi"):
            r = self.r(t)
            self.assertEqual((r["t"], r["f"], r["r"], r["pr"], r["act"]), ("DELL", "Citi", "B", "H", "up"))

    def test_reiterate_formats(self):
        r = self.r("Benchmark Co. Remains a Buy on Agilysys (AGYS)")
        self.assertEqual((r["t"], r["f"], r["r"], r["act"]), ("AGYS", "Benchmark", "B", "main"))
        r = self.r("Citi Maintains Corning(GLW.US) With Buy Rating, Maintains Target Price $200")
        self.assertEqual((r["t"], r["r"], r["pt"]), ("GLW", "B", 200.0))

    def test_price_target_only(self):
        r = self.r("Agilysys (NASDAQ:AGYS) Price Target Raised to $150.00 at Benchmark")
        self.assertEqual((r["t"], r["r"], r["act"], r["pt"]), ("AGYS", None, "pt_up", 150.0))

    def test_init_with_target(self):
        r = self.r("Wedbush Initiates Coverage on Nvidia (NVDA) at Outperform, PT $250")
        self.assertEqual((r["t"], r["f"], r["r"], r["act"], r["pt"]), ("NVDA", "Wedbush", "B", "init", 250.0))

    def test_noise_is_ignored(self):
        self.assertIsNone(self.r("Is Nvidia a buy after Piper Sandler's upgrade?"))
        self.assertIsNone(self.r("Benchmark Electronics stock falls after earnings"))
        self.assertIsNone(self.r("Nvidia stock rises on AI demand"))

    def test_named_analyst(self):
        p = matcher().parse("Nvidia's China market could be worth $56 billion next year, says Piper Sandler's Harsh Kumar")
        self.assertEqual(p["mention"], {"a": "Harsh Kumar", "followed": True, "t": "NVDA", "f": "Piper Sandler"})
        p = matcher().parse("Analyst Jane Doe of Wedbush initiates coverage of Best Buy with Outperform")
        self.assertEqual((p["rating"]["a"], p["rating"]["t"], p["rating"]["r"]), ("Jane Doe", "BBY", "B"))


def store(rows, mentions=None):
    tmp = Path(tempfile.mkdtemp()) / "a.json"
    s = analysts.Store(tmp)
    for r in rows:
        s.add({"src": "news", **r})
    s.mentions = mentions or {}
    return s


class StoreAndAttribution(unittest.TestCase):
    def test_dedupe_merges_name(self):
        s = store([{"d": "2026-01-05", "t": "DELL", "f": "Citi", "r": "B"},
                   {"d": "2026-01-06", "t": "DELL", "f": "Citi", "r": "B", "a": "Asiya Merchant"},
                   {"d": "2026-03-01", "t": "DELL", "f": "Citi", "r": "B"}])
        self.assertEqual(len(s.ratings), 2)
        self.assertEqual(s.ratings[0]["a"], "Asiya Merchant")

    def test_firm_level_rating_goes_to_covering_analyst(self):
        s = store([{"d": "2025-02-01", "t": "DELL", "f": "Citi", "r": "B"},
                   {"d": "2025-02-01", "t": "AMD", "f": "Citi", "r": "B"}])          # nobody follows AMD at Citi
        people = analysts.people_sets(CFG, s)[1]
        got = {(r["t"], a, via) for r, a, via in analysts.attribute(s, people)}
        self.assertEqual(got, {("DELL", "Asiya Merchant", "firm")})

    def test_switching_firms_respects_tenure(self):
        info = {"Harsh Kumar": {"firms": {"Piper Sandler": ["", "2026-06-30"], "BMO Capital": ["2026-07-01", ""]},
                                "tickers": ["NVDA"]}}
        s = store([{"d": "2025-03-01", "t": "NVDA", "f": "BMO Capital", "r": "H"},     # before joining BMO
                   {"d": "2026-09-01", "t": "NVDA", "f": "BMO Capital", "r": "B"},
                   {"d": "2025-03-02", "t": "NVDA", "f": "Piper Sandler", "r": "B"}])
        got = sorted((r["d"], r["f"]) for r, a, via in analysts.attribute(s, analysts.people_sets({**CFG, "analysts": info}, s)[1]))
        self.assertEqual(got, [("2025-03-02", "Piper Sandler"), ("2026-09-01", "BMO Capital")])


class Performance(unittest.TestCase):
    hist = {"d": ["2025-01-02", "2025-06-02", "2026-01-02", "2026-12-04"], "c": [100.0, 120.0, 150.0, 90.0]}
    spy = {"d": ["2025-01-02", "2025-06-02", "2026-01-02", "2026-12-04"], "c": [500.0, 510.0, 550.0, 560.0]}

    def test_measure_buy_and_sell(self):
        m = analysts.measure({"d": "2025-01-02"}, "B", self.hist, self.spy, TODAY)
        self.assertEqual((m["ret"], m["sret"], m["x"], m["done"]), (0.5, 0.5, 0.4, True))     # 12-month horizon
        m = analysts.measure({"d": "2026-01-02"}, "S", self.hist, self.spy, TODAY)
        self.assertEqual(m["sret"], 0.4)                                                    # 150 -> 90: sell was right

    def test_pt_only_inherits_rating(self):
        rs = [{"d": "2025-01-02", "f": "Citi", "t": "DELL", "r": "B"}, {"d": "2025-02-02", "f": "Citi", "t": "DELL"}]
        eff = analysts.effective_ratings(rs)
        self.assertEqual(eff[id(rs[1])], "B")

    def test_stats_skip_quick_repeats(self):
        rows = [{"d": "2025-01-02", "t": "X", "code": "B", "sret": .2, "sx": .1, "age": 600},
                {"d": "2025-01-20", "t": "X", "code": "B", "sret": .1, "sx": .0, "age": 580},     # repeat <30 days
                {"d": "2025-03-01", "t": "Y", "code": "S", "sret": -.1, "sx": -.2, "age": 500},
                {"d": "2026-11-30", "t": "Z", "code": "B", "sret": .3, "sx": .3, "age": 7}]       # too young
        st = analysts.stats(rows, 2)
        self.assertEqual((st["n"], st["hits"]), (2, 1))
        self.assertIsNotNone(st["score"])
        self.assertIsNone(analysts.stats(rows, 3)["score"])


class Windows(unittest.TestCase):
    def test_backfill_windows(self):
        m = analysts._months_back(TODAY, 1)
        self.assertEqual((m[0], m[-1], len(m)), (("2026-11-01", "2026-12-01"), ("2025-12-01", "2026-01-01"), 12))
        self.assertEqual(analysts._quarters_back(TODAY, 1)[0], ("2026-09-01", "2026-12-01"))


if __name__ == "__main__":
    unittest.main()


class Wiring(unittest.TestCase):
    def test_main_imports_and_push_text(self):
        from radar import main  # noqa: F401  (catches syntax errors in the orchestration module)
        self.assertIn("analysts", main.DEFAULTS)
        line = analysts.push_lines([{"a": "Asiya Merchant", "f": "Citi", "t": "DELL", "act": "up", "r": "B", "pt": 150.0}])
        self.assertEqual(line, ["Asiya Merchant (Citi): DELL upgrade naar Buy · koersdoel $150"])


class StrongAndTargets(unittest.TestCase):
    def r(self, title):
        return matcher().parse(title)["rating"]

    def test_strong_calls(self):
        self.assertEqual(self.r("Raymond James upgrades Dell (DELL) to Strong Buy from Outperform")["r"], "SB")
        self.assertEqual(self.r("Goldman Sachs adds Nvidia (NVDA) to Conviction List, Buy rating")["r"], "SB")
        self.assertEqual(self.r("Citi names Dell top pick, price target $200")["r"], "SB")
        self.assertEqual(self.r("Morgan Stanley downgrades Dell (DELL) to Strong Sell")["r"], "SS")

    def test_named_headline_without_firm(self):
        r = self.r("Harsh Kumar Sticks to His Buy Rating for Advanced Micro Devices (AMD)")
        self.assertEqual((r["a"], r["f"], r["t"], r["r"]), ("Harsh Kumar", None, "AMD", "B"))   # firm filled in later

    def test_firm_as_subject_is_not_the_rater(self):
        r = self.r("Citigroup (NYSE:C) Price Target Raised to $120.00 at Morgan Stanley")
        self.assertEqual((r["t"], r["f"], r["pt"], r["act"]), ("C", "Morgan Stanley", 120.0, "pt_up"))

    def test_money_amounts_are_not_targets(self):
        self.assertIsNone(self.r("Citi says Nvidia (NVDA) price target implies $5 trillion value"))

    def test_split_adjusted_target_and_hit(self):
        hist = {"d": ["2024-01-02", "2024-03-01", "2024-07-01", "2025-01-02", "2026-12-04"],
                "c": [50.0, 70.0, 120.0, 130.0, 180.0], "s": [["2024-06-10", 10.0]]}
        m = analysts.measure({"d": "2024-01-02", "pt": 900}, "B", hist, None, TODAY)          # $900 pre-split = $90
        self.assertEqual((m["pta"], m["up0"], m["pth"], m["ptd"]), (90.0, 0.8, True, 181))
        m = analysts.measure({"d": "2025-01-02", "pt": 300}, "B", hist, None, TODAY)
        self.assertEqual((m["pth"], round(m["pte"], 2)), (False, -0.4))                        # never reached in 12m

    def test_stats_strong_and_targets(self):
        rows = [{"d": "2025-01-02", "t": "X", "code": "SB", "sret": .3, "sx": .2, "age": 600, "pth": True, "ptd": 40,
                 "up0": .25},
                {"d": "2025-03-01", "t": "Y", "code": "B", "sret": -.1, "sx": -.2, "age": 500, "pth": False, "up0": .1},
                {"d": "2025-04-01", "t": "Z", "code": "SS", "sret": -.2, "sx": -.1, "age": 480}]
        st = analysts.stats(rows, 1)
        self.assertEqual((st["sn"], st["shr"], st["ptn"], st["pthr"], st["ptdays"]), (2, .5, 2, .5, 40))


class Pinned(unittest.TestCase):
    def test_pinned_names_are_followed(self):
        cfg = {**CFG, "analysts_pinned": ["asiya merchant", "Jane Doe (Wedbush)"]}
        collect, display = analysts.people_sets(cfg, store([]))
        self.assertTrue(collect["Asiya Merchant"]["pin"])
        self.assertEqual(collect["Jane Doe"]["firms"], ["Wedbush"])

    def test_often_named_analyst_is_auto_followed(self):
        rows = [{"d": f"2026-0{i}-01", "t": "BBY", "f": "Wedbush", "r": "B", "a": "Jane Doe", "pt": 100 + i}
                for i in range(1, 7)]
        collect, display = analysts.people_sets(CFG, store(rows))
        self.assertTrue(collect["Jane Doe"]["auto"])
        self.assertEqual(collect["Jane Doe"]["firms"], ["Wedbush"])


def _series(start, n, step):
    """n weekdays of closes starting at 100, multiplied by (1+step) per day."""
    from datetime import timedelta
    d, out, p = date.fromisoformat(start), {"d": [], "c": []}, 100.0
    while len(out["d"]) < n:
        if d.weekday() < 5:
            out["d"].append(d.isoformat()); out["c"].append(round(p, 4)); p *= 1 + step
        d += timedelta(days=1)
    return out


class Portfolio(unittest.TestCase):
    up = _series("2025-01-01", 300, 0.002)          # steadily rising stock
    spy = _series("2025-01-01", 300, 0.0)            # flat index

    def test_buy_on_rising_stock_makes_money(self):
        rows = [{"d": "2025-01-01", "t": "AAA", "code": "B"}]
        pf = analysts.portfolio(rows, {"AAA": self.up}, self.spy, TODAY)
        self.assertGreater(pf["tot"], 0.3)           # held for 12 months, then the call expires (cash)
        self.assertAlmostEqual(pf["btot"], 0.0)
        self.assertGreater(pf["annx"], 0)
        self.assertEqual(len(pf["o"]), len(pf["v"]))

    def test_sell_is_a_short_and_hold_is_cash(self):
        pf = analysts.portfolio([{"d": "2025-01-01", "t": "AAA", "code": "S"}], {"AAA": self.up}, self.spy, TODAY)
        self.assertLess(pf["tot"], 0)
        pf = analysts.portfolio([{"d": "2025-01-01", "t": "AAA", "code": "H"}], {"AAA": self.up}, self.spy, TODAY)
        self.assertEqual(pf["tot"], 0)

    def test_switch_from_buy_to_sell(self):
        down = {"d": self.up["d"], "c": self.up["c"][:150] + [self.up["c"][149] * (0.998 ** i) for i in range(1, 151)]}
        rows = [{"d": "2025-01-01", "t": "AAA", "code": "B"}, {"d": down["d"][150], "t": "AAA", "code": "S"}]
        pf = analysts.portfolio(rows, {"AAA": down}, self.spy, TODAY)
        self.assertGreater(pf["tot"], 0.5)           # right both ways


class MoreData(unittest.TestCase):
    def test_backfill_includes_discovery_sweeps(self):
        s = store([])
        col = analysts.Collector(CFG, s, analysts.Matcher({**TMAP, "AAPL": {"name": "APPLE INC"}}, {}, {}), {}, TODAY,
                                 lambda m: None)
        seen = []
        col._news = lambda q, w, ttl: seen.append(q) or []
        col.cfg = {**CFG, "analyst_backfill_per_run": 100000}
        col.news_backfill()
        self.assertTrue(any(q.startswith('site:tipranks.com') and "after:" in q for q in seen))
        self.assertTrue(any(q.startswith("AAPL analyst") for q in seen))
        self.assertIn("AAPL", col.stocks())


class EarlySignals(unittest.TestCase):
    leaders = [{"a": "Top One", "score": 80}, {"a": "Top Two", "score": 70}, {"a": "Weak", "score": 30},
               {"a": "Pinned Guy", "score": None, "pin": True}]

    def test_top_analysts(self):
        top = analysts.top_analysts(self.leaders, {**CFG, "analyst_top_n": 2})
        self.assertEqual(set(top), {"Top One", "Top Two", "Pinned Guy"})
        self.assertEqual(top["Top One"], 0.8)

    def test_bullish(self):
        self.assertTrue(analysts.bullish({"r": "B", "act": "up"}))
        self.assertTrue(analysts.bullish({"code": "SB", "act": "main"}))
        self.assertFalse(analysts.bullish({"r": "B", "act": "main"}))      # a plain reiteration is not news
        self.assertFalse(analysts.bullish({"r": "S", "act": "init"}))

    def test_cluster_and_new_top_call(self):
        top = {"Top One": 0.8, "Top Two": 0.7}
        r1, r2, r3 = {}, {}, {}
        pairs = [(r1, "Top One", "name"), (r2, "Top Two", "name"), (r3, "Weak", "name")]
        rows = [{"d": "2026-11-30", "t": "AAA", "a": "Top One", "f": "Citi", "code": "B", "act": "main", "pta": 120},
                {"d": "2026-12-06", "t": "AAA", "a": "Top Two", "f": "UBS", "code": "SB", "r": "SB", "act": "up", "pta": 140},
                {"d": "2026-12-06", "t": "AAA", "a": "Weak", "f": "BofA", "code": "B", "r": "B", "act": "up"}]
        e = analysts.early_signals(rows, {id(r2), id(r3)}, pairs, top, TODAY, {"AAA": 100.0}, set())
        self.assertEqual([x["a"] for x in e["top"]], ["Top Two"])         # the weak analyst is not a top signal
        self.assertEqual(e["clusters"][0]["t"], "AAA")
        self.assertEqual(e["clusters"][0]["n"], 2)
        self.assertAlmostEqual(e["clusters"][0]["up"], 0.3)
        e = analysts.early_signals(rows, set(), pairs, top, TODAY, {"AAA": 100.0}, set())
        self.assertEqual(e["clusters"], [])                                 # nothing new this run: no push
