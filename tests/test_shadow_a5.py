"""Unit tests for the Formula A5 shadow test."""
import ast
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "grok", "gex-backtest"))

import formula_a5  # noqa: E402
import shadow_a5  # noqa: E402
import shadow_report  # noqa: E402
import update_levels  # noqa: E402

ET = ZoneInfo("America/New_York")


def et(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=ET)


def fixture_opts(spot=500.0):
    """Small QQQ-like chain: 1-30 DTE, smile IV, heavier OI above and below spot."""
    opts = []
    for dte, T in ((1, 1 / 365), (7, 7 / 365), (14, 14 / 365), (30, 30 / 365)):
        for k in range(int(spot) - 25, int(spot) + 26):
            iv = 0.18 + 0.002 * abs(k - spot)
            # Call OI peak above spot, put OI peak below spot.
            call_oi = 800 + (4000 if k == int(spot) + 8 else 0) + (1500 if k == int(spot) + 12 else 0)
            put_oi = 800 + (4000 if k == int(spot) - 8 else 0) + (1500 if k == int(spot) - 12 else 0)
            opts.append({"call": True, "strike": float(k), "T": T, "days": dte, "iv": iv, "oi": float(call_oi)})
            opts.append({"call": False, "strike": float(k), "T": T, "days": dte, "iv": iv + 0.01, "oi": float(put_oi)})
    return opts


def live_payload(spot_mnq=20500.0):
    return {
        "mnq_price": spot_mnq,
        "expected_move_mnq": 180,
        "levels": [
            {"name": "Call Wall", "mnq": spot_mnq + 120},
            {"name": "Put Wall", "mnq": spot_mnq - 110},
            {"name": "King", "mnq": spot_mnq + 10},
            {"name": "G-Flip", "mnq": spot_mnq - 40},
        ],
    }


def bars_for(session_date, high, low, close, open_=None, overnight_high=None, overnight_low=None):
    open_ = close if open_ is None else open_
    stamps = [f"{session_date} 09:30", f"{session_date} 12:00", f"{session_date} 15:59"]
    opens = [open_, high, close]
    highs = [open_, high, close]
    lows = [open_, low, close]
    closes = [open_, (high + low) / 2.0, close]
    if overnight_high is not None or overnight_low is not None:
        stamps = [f"{session_date} 08:00"] + stamps + [f"{session_date} 17:00"]
        oh = overnight_high if overnight_high is not None else high
        ol = overnight_low if overnight_low is not None else low
        opens = [open_, *opens, close]
        highs = [oh, *highs, close]
        lows = [ol, *lows, close]
        closes = [open_, *closes, close]
    idx = pd.to_datetime(stamps).tz_localize(ET)
    return pd.DataFrame(
        {"Open": opens, "High": highs, "Low": lows, "Close": closes},
        index=idx,
    )


def imported_modules(path):
    with open(path) as f:
        tree = ast.parse(f.read(), filename=path)
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


class TestA5FromFixture(unittest.TestCase):
    def test_a5_levels_from_fixture_chain(self):
        spot, mnq = 500.0, 20500.0
        lv = formula_a5.compute_a5_levels(spot, mnq, fixture_opts(spot), min_dte=1)
        self.assertIsNotNone(lv)
        self.assertIsNotNone(lv["cw1"])
        self.assertIsNotNone(lv["pw1"])
        self.assertGreater(lv["cw1"], mnq)
        self.assertLess(lv["pw1"], mnq)
        self.assertIsNotNone(lv["king"])
        self.assertEqual(lv["min_dte"], 1)

    def test_a5_matches_backtest_engine_on_same_chain(self):
        try:
            from multiyear_engine import compute_day_mnq_levels_v4, FORMULA_A3_CFG
        except Exception as e:
            self.skipTest(f"backtest engine not importable: {e}")
        A5 = dict(FORMULA_A3_CFG, centroid_mode="bin_centroid", flip_max_dte=30,
                  flip_unweighted=True, aux_centroid=True)
        spot, mnq = 500.0, 20500.0
        ratio = mnq / spot
        opts = fixture_opts(spot)
        ch = formula_a5.chain_from_live_opts(opts, min_dte=0)
        ours = formula_a5.compute_day_mnq_levels_a5(spot, mnq, ratio, ch, dict(formula_a5.A5_CFG, min_dte=1))
        theirs = compute_day_mnq_levels_v4(spot, mnq, ratio, ratio, ch, A5)
        self.assertIsNotNone(ours)
        self.assertIsNotNone(theirs)
        for key in ("cw1", "pw1", "king", "charm", "vex", "flip", "em"):
            a, b = ours[key], theirs[key]
            if b != b:  # NaN
                self.assertIsNone(a)
            else:
                self.assertAlmostEqual(a, float(b), places=1, msg=key)


class TestRunTypeAndFilters(unittest.TestCase):
    def test_5pm_vs_morning_tagging(self):
        self.assertEqual(shadow_a5.run_type_from_et(et(2026, 12, 24, 6, 30)), "morning")
        self.assertEqual(shadow_a5.run_type_from_et(et(2026, 12, 24, 17, 0)), "5pm")
        self.assertEqual(shadow_a5.run_type_from_et(et(2026, 12, 24, 17, 30)), "5pm")
        self.assertEqual(shadow_a5.run_type_from_et(et(2026, 7, 15, 18, 0)), "5pm")  # 22:00 UTC in summer
        self.assertEqual(shadow_a5.run_type_from_et(et(2026, 12, 24, 13, 0)), "other")

    def test_morning_snapshot_is_not_eligible(self):
        snap = shadow_a5.build_snapshot(
            500.0, fixture_opts(), 20500.0, live_payload(), now=et(2026, 12, 24, 6, 30), a5_sha="abc",
        )
        self.assertEqual(snap["run_type"], "morning")
        self.assertFalse(snap["eligible_for_scoring"])
        self.assertFalse(snap["scored"])

    def test_5pm_snapshot_is_eligible_on_trading_day(self):
        snap = shadow_a5.build_snapshot(
            500.0, fixture_opts(), 20500.0, live_payload(), now=et(2026, 12, 24, 17, 5), a5_sha="abc",
        )
        self.assertEqual(snap["run_type"], "5pm")
        self.assertTrue(snap["eligible_for_scoring"])
        self.assertIn("timestamp_utc", snap)
        self.assertIn("timestamp_et", snap)
        self.assertEqual(snap["live_version"], formula_a5.LIVE_VERSION)
        self.assertEqual(snap["a5_version"], "A5")
        self.assertEqual(snap["a5_code_sha"], "abc")
        self.assertEqual(snap["contract_count"], len(fixture_opts()))
        self.assertEqual(snap["iv_filtered_count"], len(fixture_opts()))

    def test_content_hash_is_sha256_of_a5_files(self):
        h1 = shadow_a5.a5_code_sha()
        h2 = shadow_a5.a5_code_sha()
        self.assertTrue(h1.startswith("sha256:"))
        self.assertEqual(h1, h2)
        self.assertEqual(h1, shadow_report.current_a5_content_hash())
        snap = shadow_a5.build_snapshot(
            500.0, fixture_opts(), 20500.0, live_payload(), now=et(2026, 12, 24, 17, 5),
        )
        self.assertEqual(snap["a5_code_sha"], h1)

    def test_weekend_and_holiday_are_skipped(self):
        self.assertTrue(shadow_a5.is_weekend(datetime(2026, 12, 26).date()))
        self.assertTrue(shadow_a5.is_market_holiday(datetime(2026, 12, 25).date()))
        self.assertFalse(shadow_a5.is_trading_day(datetime(2026, 12, 25).date()))
        self.assertEqual(shadow_a5.next_trading_day(datetime(2026, 12, 24).date()).isoformat(), "2026-12-28")
        snap = shadow_a5.build_snapshot(
            500.0, fixture_opts(), 20500.0, live_payload(), now=et(2026, 12, 25, 17, 0), a5_sha="abc",
        )
        self.assertFalse(snap["eligible_for_scoring"])
        self.assertEqual(snap["skip_reason"], "holiday")

    def test_roll_seam_matches_backtest_one_percent_filter(self):
        self.assertFalse(shadow_a5.is_roll_seam(41.50, 41.70))  # ~0.48%
        self.assertTrue(shadow_a5.is_roll_seam(41.50, 42.10))   # ~1.45%


class TestHitHoldScoring(unittest.TestCase):
    def test_25pt_and_10pt_touch_hold(self):
        levels = {"cw1": 21000.0, "pw1": 20000.0}
        # High comes within 25 of CW but not 10; close back below CW -> 25 held, 10 not touched.
        ohlc = {"high": 20980.0, "low": 20100.0, "close": 20900.0}
        s25 = shadow_a5.score_walls(levels, ohlc, 25.0)
        s10 = shadow_a5.score_walls(levels, ohlc, 10.0)
        self.assertTrue(s25["cw1"]["touched"])
        self.assertTrue(s25["cw1"]["held"])
        self.assertFalse(s10["cw1"]["touched"])
        self.assertEqual(s25["n"], 1)
        self.assertEqual(s25["held"], 1)

        # Put wall: low within 10, close back above -> both 25 and 10 held.
        ohlc2 = {"high": 20500.0, "low": 19995.0, "close": 20040.0}
        p25 = shadow_a5.score_walls(levels, ohlc2, 25.0)
        p10 = shadow_a5.score_walls(levels, ohlc2, 10.0)
        self.assertTrue(p25["pw1"]["touched"] and p25["pw1"]["held"])
        self.assertTrue(p10["pw1"]["touched"] and p10["pw1"]["held"])

        # Touched CW but close through it -> not held.
        ohlc3 = {"high": 21010.0, "low": 20800.0, "close": 21020.0}
        br = shadow_a5.score_walls(levels, ohlc3, 25.0)
        self.assertTrue(br["cw1"]["touched"])
        self.assertFalse(br["cw1"]["held"])

    def test_session_ohlc_from_existing_bars(self):
        bars = bars_for("2026-12-28", high=20600.0, low=20300.0, close=20510.0, open_=20480.0)
        ohlc = shadow_a5.session_ohlc_from_bars(bars, datetime(2026, 12, 28).date())
        self.assertEqual(ohlc["high"], 20600.0)
        self.assertEqual(ohlc["low"], 20300.0)
        self.assertEqual(ohlc["close"], 20510.0)
        self.assertEqual(ohlc["window"], "cash_0930_1600_et")

    def test_full_day_ohlc_logged_beside_cash_session(self):
        bars = bars_for(
            "2026-12-28", high=20600.0, low=20300.0, close=20510.0, open_=20480.0,
            overnight_high=20850.0, overnight_low=20100.0,
        )
        cash = shadow_a5.session_ohlc_from_bars(bars, datetime(2026, 12, 28).date())
        full = shadow_a5.full_day_ohlc_from_bars(bars, datetime(2026, 12, 28).date())
        self.assertEqual(cash["high"], 20600.0)
        self.assertEqual(cash["low"], 20300.0)
        self.assertEqual(full["high"], 20850.0)
        self.assertEqual(full["low"], 20100.0)
        self.assertEqual(full["window"], "full_day_et")


class TestIsolationAndLog(unittest.TestCase):
    def test_forced_shadow_error_does_not_fail_live_pipeline(self):
        with tempfile.TemporaryDirectory() as td:
            live_path = os.path.join(td, "levels.json")
            payload = {"generated_et": "2026-12-24 17:05", "mnq_price": 20500.0, "levels": []}
            with open(live_path, "w") as f:
                json.dump(payload, f)
            with open(live_path) as f:
                before = f.read()

            called = {"n": 0}

            def boom(*_a, **_k):
                called["n"] += 1
                raise RuntimeError("forced A5 failure")

            import shadow_a5 as sa
            orig = sa.run_after_levels
            sa.run_after_levels = boom
            try:
                update_levels.run_shadow_isolated(500.0, [], 20500.0, payload, shadow_dir=td)
            finally:
                sa.run_after_levels = orig
            with open(live_path) as f:
                after = f.read()
            self.assertEqual(called["n"], 1)
            self.assertEqual(before, after)
            self.assertEqual(json.loads(after)["mnq_price"], 20500.0)

    def test_snapshot_writes_only_shadow_files_and_dedups(self):
        with tempfile.TemporaryDirectory() as td:
            live = live_payload()
            snap = shadow_a5.run_after_levels(
                500.0, fixture_opts(), 20500.0, live,
                mnq_bars=None, now=et(2026, 12, 24, 17, 5), shadow_dir=td,
            )
            self.assertEqual(snap["run_type"], "5pm")
            self.assertTrue(os.path.exists(os.path.join(td, "levels_a5.json")))
            log_path = os.path.join(td, "score_log.jsonl")
            with open(log_path) as f:
                lines = f.read().strip().splitlines()
            self.assertEqual(len(lines), 1)
            shadow_a5.run_after_levels(
                500.0, fixture_opts(), 20500.0, live,
                mnq_bars=None, now=et(2026, 12, 24, 17, 40), shadow_dir=td,
            )
            with open(log_path) as f:
                lines2 = f.read().strip().splitlines()
            self.assertEqual(len(lines2), 1)

    def test_scores_5pm_on_next_session_and_skips_roll_day(self):
        with tempfile.TemporaryDirectory() as td:
            live = live_payload()
            shadow_a5.run_after_levels(
                500.0, fixture_opts(), 20500.0, live,
                now=et(2026, 12, 24, 17, 5), shadow_dir=td,
            )
            # Next trading day after Thu 2026-12-24 is Mon 2026-12-28 (Fri is Christmas).
            bars = bars_for("2026-12-28", high=20640.0, low=20380.0, close=20520.0)
            shadow_a5.run_after_levels(
                501.0, fixture_opts(501.0), 20540.0, live_payload(20540.0),
                mnq_bars=bars, now=et(2026, 12, 28, 17, 10), shadow_dir=td,
            )
            with open(os.path.join(td, "score_log.jsonl")) as f:
                rows = [json.loads(x) for x in f if x.strip()]
            kinds = [r["type"] for r in rows]
            self.assertIn("score", kinds)
            score = [r for r in rows if r["type"] == "score"][0]
            self.assertEqual(score["snapshot_date"], "2026-12-24")
            self.assertEqual(score["scored_session"], "2026-12-28")
            self.assertTrue(score["counts_toward_60"])
            self.assertIn("live_25", score)
            self.assertIn("a5_10", score)
            self.assertIn("a5_king", score)
            self.assertIn("ohlc_cash", score)
            self.assertIn("ohlc_full_day", score)
            self.assertEqual(score["scoring_window"], "cash_0930_1600_et")
            self.assertEqual(score["ohlc"]["window"], "cash_0930_1600_et")

        with tempfile.TemporaryDirectory() as td:
            live = live_payload()
            shadow_a5.run_after_levels(
                500.0, fixture_opts(), 20500.0, live,
                now=et(2026, 12, 24, 17, 5), shadow_dir=td,
            )
            # Force a >1% ratio jump on the next session: 20500/500=41.0 vs 22000/500=44.0
            bars = bars_for("2026-12-28", high=22100.0, low=21900.0, close=22000.0)
            shadow_a5.run_after_levels(
                500.0, fixture_opts(), 22000.0, live_payload(22000.0),
                mnq_bars=bars, now=et(2026, 12, 28, 17, 10), shadow_dir=td,
            )
            with open(os.path.join(td, "score_log.jsonl")) as f:
                rows = [json.loads(x) for x in f if x.strip()]
            skips = [r for r in rows if r["type"] == "skip"]
            self.assertTrue(skips)
            self.assertEqual(skips[0]["skip_reason"], "roll_seam")
            self.assertFalse(skips[0]["counts_toward_60"])


class TestReportAndPermutation(unittest.TestCase):
    def test_signflip_pvalue_detects_consistent_gap(self):
        # A5 holds every day, Live never holds: gap is large, p should be small.
        live = [(0, 2)] * 12
        a5 = [(2, 2)] * 12
        p = shadow_report.paired_signflip_pvalue(live, a5, n_perm=2000, seed=1)
        self.assertIsNotNone(p)
        self.assertLess(p, 0.05)

        # Identical daily results: p should not look significant.
        same = [(1, 2)] * 12
        p2 = shadow_report.paired_signflip_pvalue(same, same, n_perm=2000, seed=1)
        self.assertGreater(p2, 0.05)

    def test_report_counts_days_gap_and_sha_change(self):
        rows = []
        for i, day in enumerate(["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-07", "2026-12-08"]):
            sha = "sha-aaa" if i < 5 else "sha-bbb"
            rows.append({
                "type": "snapshot", "date": day, "run_type": "5pm",
                "eligible_for_scoring": True, "a5_code_sha": sha,
            })
            rows.append({
                "type": "score", "snapshot_date": day, "run_type": "5pm",
                "counts_toward_60": True, "a5_code_sha": sha,
                "live_25": {"n": 2, "held": 1},
                "a5_25": {"n": 2, "held": 2},
                "live_10": {"n": 2, "held": 1},
                "a5_10": {"n": 2, "held": 1},
            })
        # Morning snapshot must not add a scored day.
        rows.append({"type": "snapshot", "date": "2026-12-08", "run_type": "morning",
                     "eligible_for_scoring": False, "a5_code_sha": "sha-bbb"})
        rep = shadow_report.build_report(rows)
        self.assertEqual(rep["days_scored"], 6)
        self.assertAlmostEqual(rep["live_25"]["rate"], 0.5)
        self.assertAlmostEqual(rep["a5_25"]["rate"], 1.0)
        self.assertGreater(rep["gap_25"], 0)
        self.assertIsNotNone(rep["p_signflip_25"])
        self.assertTrue(rep["sha"]["changed"])

        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "score_log.jsonl")
            with open(path, "w") as f:
                for r in rows:
                    f.write(json.dumps(r) + "\n")
            rc = shadow_report.main(["--log", path])
            self.assertEqual(rc, 0)

    def test_days_missed_counts_trading_gaps_not_weekends_or_holidays(self):
        rows = [
            {"type": "snapshot", "date": "2026-12-23", "run_type": "5pm", "eligible_for_scoring": True},
            {"type": "snapshot", "date": "2026-12-28", "run_type": "5pm", "eligible_for_scoring": True},
            {"type": "score", "snapshot_date": "2026-12-23", "counts_toward_60": True,
             "live_25": {"n": 1, "held": 1}, "a5_25": {"n": 1, "held": 1},
             "live_10": {"n": 1, "held": 1}, "a5_10": {"n": 1, "held": 1}},
        ]
        # 2026-12-24 is a trading day with no 5pm snapshot. 12-25 holiday, 12-26/27 weekend.
        missed = shadow_report.days_missed(rows)
        self.assertEqual(missed["days_missed"], 1)
        self.assertEqual(missed["missed_dates"], ["2026-12-24"])
        self.assertEqual(missed["expected_trading_days"], 3)  # 23, 24, 28
        rep = shadow_report.build_report(rows)
        self.assertEqual(rep["days_missed"], 1)
        self.assertEqual(rep["days_scored"], 1)
        self.assertEqual(rep["target_days"], 60)


class TestChainQualityAndImports(unittest.TestCase):
    def test_iv_filter_count_drops_junk_rows(self):
        opts = fixture_opts()
        opts.append({"call": True, "strike": 500.0, "T": 0.1, "days": 7, "iv": 0.01, "oi": 100.0})
        opts.append({"call": False, "strike": 500.0, "T": 0.1, "days": 7, "iv": 0.20, "oi": 0.0})
        n, kept = shadow_a5.chain_quality_counts(opts)
        self.assertEqual(n, len(opts))
        self.assertEqual(kept, len(fixture_opts()))

    def test_a5_stays_decoupled_from_live_gex(self):
        gex_imports = imported_modules(os.path.join(ROOT, "engine", "gex.py"))
        a5_imports = imported_modules(os.path.join(ROOT, "engine", "formula_a5.py"))
        self.assertNotIn("formula_a5", gex_imports)
        self.assertNotIn("shadow_a5", gex_imports)
        self.assertNotIn("gex", a5_imports)


if __name__ == "__main__":
    unittest.main()
