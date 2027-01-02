"""Fallback tests for the 30-minute options-chain refresh trial."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import gex  # noqa: E402
import refresh_chain  # noqa: E402
import update_levels  # noqa: E402

ET = ZoneInfo("America/New_York")


def et(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=ET)


def smile_opts(spot=670.0, days=(1, 5, 12)):
    opts = []
    for d in days:
        for k in range(int(spot) - 20, int(spot) + 21):
            iv = 0.14 + 0.002 * abs(k - spot) + 0.004 * d
            opts.append({
                "call": True, "strike": float(k), "T": max(d, 0.2) / 365.0,
                "days": d, "iv": iv, "oi": 150.0,
            })
            opts.append({
                "call": False, "strike": float(k), "T": max(d, 0.2) / 365.0,
                "days": d, "iv": iv + 0.01, "oi": 140.0,
            })
    return opts


def write_good_snapshot(folder, generated="2027-01-02 10:00"):
    levels_path = os.path.join(folder, "levels.json")
    compact_path = os.path.join(folder, "chain_compact.json")
    opts = smile_opts()
    data = update_levels.build(670.0, opts, 27800.0, "test")
    data["generated_et"] = generated
    data["paste_line"] = "KEEP-ME"
    with open(levels_path, "w") as f:
        json.dump(data, f)
    compact = update_levels.build_chain_compact(670.0, opts, 27800.0)
    compact["updated_et"] = generated
    with open(compact_path, "w") as f:
        json.dump(compact, f)
    return levels_path, compact_path, data, compact


class FakeTicker:
    def __init__(self, options=None, chains=None, options_error=None, chain_error=None):
        self.options = options or []
        self._chains = chains or {}
        self._options_error = options_error
        self._chain_error = chain_error
        self.fast_info = {"last_price": 670.0}
        self.info = {}

    def history(self, period="5d", interval=None):
        import pandas as pd
        idx = pd.to_datetime(["2027-01-02 10:00"])
        return pd.DataFrame({"Close": [670.0]}, index=idx)

    def option_chain(self, exp):
        if self._chain_error:
            raise self._chain_error
        return self._chains[exp]


class Chain:
    def __init__(self, calls, puts):
        self.calls = calls
        self.puts = puts


class TestWindowAndSwitch(unittest.TestCase):
    def test_weekday_window(self):
        self.assertTrue(refresh_chain.in_refresh_window(et(2027, 1, 4, 6, 30)))
        self.assertTrue(refresh_chain.in_refresh_window(et(2027, 1, 4, 18, 0)))
        self.assertFalse(refresh_chain.in_refresh_window(et(2027, 1, 4, 6, 29)))
        self.assertFalse(refresh_chain.in_refresh_window(et(2027, 1, 4, 18, 1)))
        self.assertFalse(refresh_chain.in_refresh_window(et(2027, 1, 3, 12, 0)))  # Sunday

    def test_trial_switch_and_end_date(self):
        ok, _ = refresh_chain.trial_active(et(2027, 1, 4, 10, 0), switch="on", until="2027-01-09")
        self.assertTrue(ok)
        ok, why = refresh_chain.trial_active(et(2027, 1, 4, 10, 0), switch="off", until="2027-01-09")
        self.assertFalse(ok)
        self.assertIn("off", why)
        ok, why = refresh_chain.trial_active(et(2027, 1, 10, 10, 0), switch="on", until="2027-01-09")
        self.assertFalse(ok)
        self.assertIn("ended", why)


class TestYahooRateLimit(unittest.TestCase):
    def test_rate_limit_helper(self):
        self.assertTrue(gex.is_yahoo_rate_limit("HTTP Error 429: Too Many Requests"))
        self.assertTrue(gex.is_yahoo_rate_limit("Too Many Requests"))
        self.assertFalse(gex.is_yahoo_rate_limit("timeout"))

    def test_load_yahoo_rejects_429_chain(self):
        ticker = FakeTicker(
            options=["2027-01-08"],
            chain_error=Exception("HTTP Error 429: Too Many Requests"),
        )
        with self.assertRaises(gex.SnapshotRejected) as ctx:
            gex.load_yahoo(now=et(2027, 1, 4, 11, 0), ticker=ticker)
        self.assertIn("429", str(ctx.exception))


class TestKeepLastGoodChain(unittest.TestCase):
    def test_429_keeps_previous_levels_and_marks_age(self):
        with tempfile.TemporaryDirectory() as tmp:
            levels_path, compact_path, old, old_compact = write_good_snapshot(tmp)
            old_contracts = list(old_compact["contracts"])

            def boom(now=None):
                raise gex.SnapshotRejected("Yahoo rate-limited the options chain (HTTP 429)")

            result = refresh_chain.refresh_chain(
                now=et(2027, 1, 4, 11, 0),
                load_fn=boom,
                mnq=27800.0,
                source="test",
                levels_path=levels_path,
                compact_path=compact_path,
                force=True,
            )
            self.assertFalse(result["ok"])
            self.assertTrue(result["kept_previous"])
            with open(levels_path) as f:
                kept = json.load(f)
            with open(compact_path) as f:
                kept_compact = json.load(f)
            self.assertEqual(kept["generated_et"], "2027-01-02 10:00")
            self.assertEqual(kept["paste_line"], "KEEP-ME")
            self.assertEqual(kept["levels"], old["levels"])
            self.assertFalse(kept["chain_ok"])
            self.assertTrue(kept["chain_kept_previous"])
            self.assertEqual(kept["last_refresh_attempt_et"], "2027-01-04 11:00")
            self.assertIn("429", kept["chain_refresh_note"])
            self.assertEqual(kept_compact["contracts"], old_contracts)
            self.assertTrue(kept_compact["chain_kept_previous"])
            self.assertEqual(kept_compact["updated_et"], "2027-01-02 10:00")

    def test_empty_chain_does_not_blank_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            levels_path, compact_path, old, _compact = write_good_snapshot(tmp)

            def empty(now=None):
                return 670.0, []

            result = refresh_chain.refresh_chain(
                now=et(2027, 1, 4, 11, 30),
                load_fn=empty,
                mnq=27800.0,
                levels_path=levels_path,
                compact_path=compact_path,
                force=True,
            )
            self.assertFalse(result["ok"])
            with open(levels_path) as f:
                kept = json.load(f)
            self.assertEqual(kept["generated_et"], old["generated_et"])
            self.assertTrue(kept["levels"])
            self.assertTrue(kept["chain_kept_previous"])

    def test_junk_flat_chain_keeps_previous(self):
        with tempfile.TemporaryDirectory() as tmp:
            levels_path, compact_path, old, _compact = write_good_snapshot(tmp)
            flat = []
            for k in range(650, 691):
                flat.append({
                    "call": True, "strike": float(k), "T": 5 / 365.0,
                    "days": 5, "iv": 0.063, "oi": 100.0,
                })
                flat.append({
                    "call": False, "strike": float(k), "T": 5 / 365.0,
                    "days": 5, "iv": 0.063, "oi": 100.0,
                })

            def junk(now=None):
                return 670.0, flat

            result = refresh_chain.refresh_chain(
                now=et(2027, 1, 4, 12, 0),
                load_fn=junk,
                mnq=27800.0,
                levels_path=levels_path,
                compact_path=compact_path,
                force=True,
            )
            self.assertFalse(result["ok"])
            with open(levels_path) as f:
                kept = json.load(f)
            self.assertEqual(kept["paste_line"], "KEEP-ME")
            self.assertEqual(kept["generated_et"], old["generated_et"])

    def test_success_writes_fresh_chain_and_clears_fallback_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            levels_path, compact_path, _old, _compact = write_good_snapshot(tmp)
            opts = smile_opts()

            def good(now=None):
                return 671.0, opts

            result = refresh_chain.refresh_chain(
                now=et(2027, 1, 4, 12, 30),
                load_fn=good,
                mnq=27810.0,
                source="test",
                levels_path=levels_path,
                compact_path=compact_path,
                force=True,
            )
            self.assertTrue(result["ok"])
            with open(levels_path) as f:
                fresh = json.load(f)
            with open(compact_path) as f:
                compact = json.load(f)
            self.assertEqual(fresh["generated_et"], "2027-01-04 12:30")
            self.assertTrue(fresh["chain_ok"])
            self.assertFalse(fresh["chain_kept_previous"])
            self.assertNotEqual(fresh.get("paste_line"), "KEEP-ME")
            self.assertTrue(compact["contracts"])
            self.assertTrue(compact["chain_ok"])
            self.assertEqual(compact["updated_et"], "2027-01-04 12:30")

    def test_missing_previous_file_does_not_write_blank_levels(self):
        with tempfile.TemporaryDirectory() as tmp:
            levels_path = os.path.join(tmp, "levels.json")
            compact_path = os.path.join(tmp, "chain_compact.json")

            def boom(now=None):
                raise RuntimeError("HTTP Error 429: Too Many Requests")

            refresh_chain.refresh_chain(
                now=et(2027, 1, 4, 13, 0),
                load_fn=boom,
                levels_path=levels_path,
                compact_path=compact_path,
                force=True,
            )
            self.assertFalse(os.path.exists(levels_path))

    def test_keep_previous_helper_stamps_without_changing_generated_et(self):
        with tempfile.TemporaryDirectory() as tmp:
            levels_path, compact_path, old, _c = write_good_snapshot(tmp)
            ok = update_levels.keep_previous(
                "Yahoo rate-limited the options chain (HTTP 429)",
                levels_path=levels_path,
                compact_path=compact_path,
                now=et(2027, 1, 4, 14, 0),
            )
            self.assertTrue(ok)
            with open(levels_path) as f:
                kept = json.load(f)
            self.assertEqual(kept["generated_et"], old["generated_et"])
            self.assertEqual(kept["last_refresh_attempt_et"], "2027-01-04 14:00")


class TestWorkflowGuard(unittest.TestCase):
    def test_workflow_has_one_switch_and_shared_concurrency(self):
        path = os.path.join(ROOT, ".github", "workflows", "options-30m.yml")
        with open(path) as f:
            text = f.read()
        self.assertIn('OPTIONS_CHAIN_30M_TRIAL: "on"', text)
        self.assertIn("group: data-update", text)
        self.assertIn("cancel-in-progress: false", text)
        self.assertIn("python engine/refresh_chain.py", text)
        with open(os.path.join(ROOT, ".github", "workflows", "live.yml")) as live_f:
            live = live_f.read()
        self.assertIn("group: data-update", live)
        self.assertIn('cron: "*/5 * * * *"', live)


if __name__ == "__main__":
    unittest.main()
