"""Unit tests for heatmap buckets, 0DTE IV placeholders, and per-expiry Greeks."""
import os
import sys
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import pandas as pd  # noqa: E402
import gex  # noqa: E402
import update_levels  # noqa: E402

ET = ZoneInfo("America/New_York")


def opt(days, strike=670.0, iv=0.16, oi=200.0, call=True, T=None):
    return {
        "call": call,
        "strike": float(strike),
        "T": T if T is not None else max(days, 0.2) / 365.0,
        "days": days,
        "iv": iv,
        "oi": oi,
    }


def chain_for_days(days_list, spot=670.0):
    opts = []
    for d in days_list:
        for k in range(int(spot) - 20, int(spot) + 21):
            smile = 0.14 + 0.002 * abs(k - spot) + 0.004 * d
            opts.append(opt(d, k, smile, 150, True))
            opts.append(opt(d, k, smile + 0.01, 140, False))
    return opts


class TestPlaceholderIv(unittest.TestCase):
    def test_yahoo_25_percent_is_treated_as_missing(self):
        self.assertTrue(gex.is_yahoo_placeholder_iv(0.25))
        self.assertTrue(gex.is_yahoo_placeholder_iv(25.0))
        self.assertIsNone(gex._usable_yahoo_iv(0.25))
        self.assertAlmostEqual(gex._usable_yahoo_iv(0.18), 0.18)

    def test_placeholder_prefers_mid_invert(self):
        spot, T = 670.0, 2.0 / 365.0
        mid = gex.bs_price(spot, 670.0, T, 0.12, call=True)
        calls = [{
            "strike": 670.0, "impliedVolatility": 0.25, "openInterest": 500,
            "bid": mid - 0.02, "ask": mid + 0.02, "lastPrice": mid,
        }]
        puts = [{
            "strike": 670.0, "impliedVolatility": 0.25, "openInterest": 500,
            "bid": mid - 0.02, "ask": mid + 0.02, "lastPrice": mid,
        }]
        resolved, _ = gex.resolve_chain_iv(
            gex._collect_side(pd.DataFrame(calls), True),
            gex._collect_side(pd.DataFrame(puts), False),
            spot, T,
        )
        self.assertTrue(resolved)
        for row in resolved:
            self.assertFalse(gex.is_yahoo_placeholder_iv(row["iv"]))
            self.assertLess(abs(row["iv"] - 0.12), 0.03)

    def test_flat_25_0dte_row_is_flagged(self):
        grp = [opt(0, 660 + i, 0.25, 100, True) for i in range(8)]
        grp += [opt(0, 660 + i, 0.25, 100, False) for i in range(8)]
        self.assertTrue(gex.iv_group_is_placeholder(grp, spot=670.0))
        status = gex.zero_dte_status(grp, spot=670.0, now=datetime(2026, 12, 24, 11, 0, tzinfo=ET))
        self.assertEqual(status["status"], "placeholder")
        self.assertIn("25%", status["note"])

    def test_real_smile_is_not_placeholder(self):
        grp = [opt(0, 660 + i, 0.12 + 0.004 * abs(i - 10), 100, True) for i in range(16)]
        self.assertFalse(gex.iv_group_is_placeholder(grp, spot=670.0))


class TestHeatmapBuckets(unittest.TestCase):
    def test_christmas_weekend_snapshot_keeps_listed_days(self):
        # 2026-12-24 evening: listed expiries were 4,5,6,7,15,22,29,36.
        opts = chain_for_days([4, 5, 6, 7, 15, 22, 29, 36])
        present, omitted = gex.heatmap_buckets(opts)
        names = [b[0] for b in present]
        self.assertEqual(names, ["1w", "2w", "1m"])
        omitted_names = [o["bucket"] for o in omitted]
        self.assertIn("0d", omitted_names)
        self.assertIn("1d", omitted_names)
        self.assertIn("2d", omitted_names)
        self.assertIn("3d", omitted_names)
        two = [b for b in present if b[0] == "2w"][0]
        self.assertIn(15, two[3])

    def test_normal_week_keeps_classic_buckets(self):
        opts = chain_for_days([0, 1, 2, 3, 7, 10, 17])
        present, omitted = gex.heatmap_buckets(opts)
        names = [b[0] for b in present]
        self.assertEqual(names, ["0d", "1d", "2d", "3d", "1w", "2w", "1m"])
        self.assertEqual(omitted, [])

    def test_build_heatmap_has_no_empty_christmas_columns(self):
        opts = chain_for_days([4, 5, 6, 7, 15, 22, 29, 36], spot=680.0)
        data = update_levels.build(680.0, opts, 28200.0, "test")
        self.assertEqual(data["heatmap"]["expiries"], ["1w", "2w", "1m"])
        cols = list(zip(*[r["values"] for r in data["heatmap"]["rows"]]))
        for col in cols:
            self.assertTrue(any(abs(v) > 0 for v in col))
        self.assertEqual(data["heatmap"]["listed_days"], [4, 5, 6, 7, 15, 22, 29, 36])
        self.assertIn(data["zero_dte"]["status"], ("missing", "closed"))

    def test_placeholder_0dte_is_left_off_iv_surface(self):
        opts = chain_for_days([1, 7, 15], spot=670.0)
        opts += [opt(0, 650 + i, 0.25, 80, True) for i in range(20)]
        opts += [opt(0, 650 + i, 0.25, 80, False) for i in range(20)]
        data = update_levels.build(670.0, opts, 27800.0, "test")
        self.assertNotIn(0, data["iv_surface"]["expiries"])
        self.assertTrue(all(row["days"] != 0 for row in data["iv_by_expiry"]))
        self.assertEqual(data["zero_dte"]["status"], "placeholder")
        self.assertNotIn("0d", data["heatmap"]["expiries"])
        for row in data["heatmap"]["rows"]:
            self.assertEqual(len(row["values"]), len(data["heatmap"]["expiries"]))
        for row in data["iv_surface"]["iv"]:
            self.assertFalse(all(abs(v - 25.0) < 0.06 for v in row))


class TestGreekMatrix(unittest.TestCase):
    def test_matrix_has_real_gex_charm_vanna(self):
        opts = chain_for_days([0, 3, 10, 20], spot=670.0)
        rows = gex.greek_matrix(670.0, opts)
        buckets = [r["bucket"] for r in rows]
        self.assertEqual(buckets, ["0DTE", "1-7D", "8-14D", "15-45D"])
        for r in rows:
            self.assertGreater(r["contracts"], 0)
            self.assertTrue(any(abs(r[k]) > 0 for k in ("gex", "charm", "vanna")))
            self.assertIn("charm", r["experimental"])
            self.assertIn("vanna", r["experimental"])

    def test_holiday_week_puts_day_15_weekly_in_8_14_bucket(self):
        opts = chain_for_days([4, 5, 6, 7, 15, 22], spot=670.0)
        rows = {r["bucket"]: r for r in gex.greek_matrix(670.0, opts)}
        self.assertGreater(rows["8-14D"]["contracts"], 0)
        self.assertIn(15, rows["8-14D"]["days"])
        self.assertTrue(any(abs(rows["8-14D"][k]) > 0 for k in ("gex", "charm", "vanna")))

    def test_build_writes_backward_compatible_keys_plus_greeks(self):
        opts = chain_for_days([1, 5, 12, 20], spot=670.0)
        data = update_levels.build(670.0, opts, 27800.0, "test")
        for key in (
            "generated_et", "qqq_price", "mnq_price", "ratio", "levels",
            "gamma_by_strike", "heatmap", "iv_by_expiry", "iv_surface",
        ):
            self.assertIn(key, data)
        self.assertIn("greek_matrix", data)
        self.assertIn("bs_atm", data)
        self.assertIn("top_gex", data)
        self.assertEqual(len(data["top_gex"]), 5)
        bs = data["bs_atm"]
        self.assertIsNotNone(bs)
        for key in ("S", "sigma", "d1", "d2", "gamma", "oi"):
            self.assertIn(key, bs)
            self.assertTrue(bs[key] is not None)
        self.assertGreater(bs["oi"], 0)

    def test_closed_0dte_note_after_option_close(self):
        opts = chain_for_days([1, 4, 8], spot=670.0)
        status = gex.zero_dte_status(opts, spot=670.0, now=datetime(2026, 12, 24, 18, 10, tzinfo=ET))
        self.assertEqual(status["status"], "closed")
        self.assertIn("omitted", status["note"])


if __name__ == "__main__":
    unittest.main()
