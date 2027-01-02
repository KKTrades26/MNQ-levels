"""Fallback and schedule tests for the 30-minute options-chain trial."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from unittest import mock
from zoneinfo import ZoneInfo

import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import gex  # noqa: E402
import refresh_chain  # noqa: E402
import update_levels  # noqa: E402

ET = ZoneInfo("America/New_York")


def et(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=ET)


def write_json(path, payload, compact=False):
    with open(path, "w") as f:
        if compact:
            json.dump(payload, f, separators=(",", ":"))
        else:
            json.dump(payload, f, indent=1)


class FakeTicker:
    def __init__(self, options=None, chains=None, options_error=None, chain_error=None):
        self.options = options or []
        self._chains = chains or {}
        self._options_error = options_error
        self._chain_error = chain_error
        self.fast_info = {"last_price": 670.0}
        self.info = {}

    def history(self, period="5d", interval=None):
        idx = pd.to_datetime(["2026-12-22 15:59"])
        return pd.DataFrame({"Close": [670.0]}, index=idx)

    def option_chain(self, exp):
        if self._chain_error:
            raise self._chain_error
        return self._chains[exp]


class Chain:
    def __init__(self, calls, puts):
        self.calls = calls
        self.puts = puts


def option_frame(rows):
    return pd.DataFrame(rows)


def make_chain(spot, iv_fn, n=12, oi=100, bid=1.2, ask=1.4):
    strikes = [spot - n + i for i in range(2 * n + 1)]
    rows = []
    for k in strikes:
        rows.append({
            "strike": float(k),
            "impliedVolatility": float(iv_fn(k)),
            "openInterest": oi,
            "bid": bid,
            "ask": ask,
            "lastPrice": 1.3,
        })
    return option_frame(rows)


GOOD_LEVELS = {
    "generated_et": "2027-01-05 10:00",
    "qqq_price": 670.0,
    "mnq_price": 27800.0,
    "ratio": 41.4925,
    "levels": [{"name": "Call Wall", "qqq": 680.0, "mnq": 28215.0}],
    "options_used": 100,
}

GOOD_COMPACT = {
    "updated_et": "2027-01-05 10:00",
    "contracts": [[670.0, 0.01, 0.16, 100, 1, 0]],
    "expiry_buckets": ["1d"],
}


class TestYahooFallbackPull(unittest.TestCase):
    def test_rate_limit_on_chain_is_rejected(self):
        ticker = FakeTicker(
            options=["2026-12-23", "2026-12-24", "2026-12-26"],
            chain_error=RuntimeError("HTTP Error 429: Too Many Requests"),
        )
        with self.assertRaises(gex.SnapshotRejected) as ctx:
            gex.load_yahoo(now=et(2026, 12, 22, 11, 0), ticker=ticker)
        self.assertIn("rate-limited", str(ctx.exception).lower())

    def test_empty_expiry_list_is_rejected(self):
        ticker = FakeTicker(options=[])
        with self.assertRaises(gex.SnapshotRejected) as ctx:
            gex.load_yahoo(now=et(2026, 12, 22, 11, 0), ticker=ticker)
        self.assertIn("no QQQ expiries", str(ctx.exception))

    def test_yahoo_blocked_helper(self):
        self.assertTrue(gex.yahoo_blocked("HTTP 429 Too Many Requests"))
        self.assertTrue(gex.yahoo_blocked("Invalid crumb"))
        self.assertFalse(gex.yahoo_blocked("timeout talking to host"))


class TestKeepLastGoodChain(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.levels = os.path.join(self.tmp.name, "levels.json")
        self.compact = os.path.join(self.tmp.name, "chain_compact.json")
        write_json(self.levels, GOOD_LEVELS)
        write_json(self.compact, GOOD_COMPACT, compact=True)
        self.levels_patch = mock.patch.object(update_levels, "OUT", self.levels)
        self.compact_patch = mock.patch.object(update_levels, "COMPACT_OUT", self.compact)
        self.levels_patch.start()
        self.compact_patch.start()

    def tearDown(self):
        self.levels_patch.stop()
        self.compact_patch.stop()
        self.tmp.cleanup()

    def _levels(self):
        with open(self.levels) as f:
            return json.load(f)

    def _compact(self):
        with open(self.compact) as f:
            return json.load(f)

    def test_keep_previous_does_not_blank_levels_or_contracts(self):
        update_levels.keep_previous("Yahoo blocked or rate-limited the options chain: 429")
        levels = self._levels()
        compact = self._compact()
        self.assertEqual(levels["levels"], GOOD_LEVELS["levels"])
        self.assertEqual(levels["generated_et"], "2027-01-05 10:00")
        self.assertEqual(levels["chain_last_good_et"], "2027-01-05 10:00")
        self.assertFalse(levels["chain_refresh_ok"])
        self.assertTrue(levels["chain_kept_previous"])
        self.assertIn("429", levels["chain_refresh_error"])
        self.assertEqual(compact["contracts"], GOOD_COMPACT["contracts"])
        self.assertEqual(compact["updated_et"], "2027-01-05 10:00")
        self.assertFalse(compact["chain_refresh_ok"])

    def test_empty_chain_keeps_last_good_snapshot(self):
        with mock.patch.object(gex, "load_yahoo", return_value=(670.0, [])):
            update_levels.main(["--chain-only"])
        levels = self._levels()
        self.assertEqual(levels["qqq_price"], 670.0)
        self.assertEqual(levels["levels"][0]["name"], "Call Wall")
        self.assertTrue(levels["chain_kept_previous"])
        self.assertEqual(self._compact()["contracts"], GOOD_COMPACT["contracts"])

    def test_junk_snapshot_keeps_last_good_snapshot(self):
        with mock.patch.object(gex, "load_yahoo", side_effect=gex.SnapshotRejected("flat IV")):
            update_levels.main(["--chain-only"])
        self.assertEqual(self._levels()["generated_et"], "2027-01-05 10:00")
        self.assertIn("flat IV", self._levels()["chain_refresh_error"])

    def test_429_exception_keeps_last_good_snapshot(self):
        with mock.patch.object(gex, "load_yahoo", side_effect=RuntimeError("HTTP 429")):
            update_levels.main(["--chain-only"])
        levels = self._levels()
        self.assertEqual(levels["mnq_price"], 27800.0)
        self.assertFalse(levels["chain_refresh_ok"])
        self.assertEqual(self._compact()["contracts"][0][0], 670.0)

    def test_missing_previous_file_does_not_create_blank_levels(self):
        os.remove(self.levels)
        os.remove(self.compact)
        kept = update_levels.stamp_kept_previous("429")
        self.assertFalse(kept)
        self.assertFalse(os.path.exists(self.levels))


class TestRefreshWindowAndTrialSwitch(unittest.TestCase):
    def test_weekday_window(self):
        self.assertTrue(refresh_chain.in_refresh_window(et(2027, 1, 5, 6, 30)))
        self.assertTrue(refresh_chain.in_refresh_window(et(2027, 1, 5, 12, 0)))
        self.assertTrue(refresh_chain.in_refresh_window(et(2027, 1, 5, 18, 0)))
        self.assertFalse(refresh_chain.in_refresh_window(et(2027, 1, 5, 6, 0)))
        self.assertFalse(refresh_chain.in_refresh_window(et(2027, 1, 5, 18, 30)))
        self.assertFalse(refresh_chain.in_refresh_window(et(2027, 1, 3, 12, 0)))  # Sunday
        self.assertFalse(refresh_chain.in_refresh_window(et(2027, 1, 1, 12, 0)))  # New Year close

    def test_trial_switch_and_end_date(self):
        ok, why = refresh_chain.trial_open(now=et(2027, 1, 5, 12, 0), enabled=False)
        self.assertFalse(ok)
        self.assertIn("off", why)
        ok, why = refresh_chain.trial_open(
            now=et(2027, 1, 12, 12, 0), enabled=True, until=datetime(2027, 1, 9).date()
        )
        self.assertFalse(ok)
        self.assertIn("ended", why)
        ok, _why = refresh_chain.trial_open(
            now=et(2027, 1, 9, 12, 0), enabled=True, until=datetime(2027, 1, 9).date()
        )
        self.assertTrue(ok)

    def test_run_skips_when_switch_off(self):
        called = []
        with mock.patch.object(refresh_chain, "trial_enabled", return_value=False):
            result = refresh_chain.run(now=et(2027, 1, 5, 12, 0), pull=lambda: called.append(1))
        self.assertEqual(result, "skipped")
        self.assertEqual(called, [])

    def test_run_pulls_inside_window(self):
        called = []
        with mock.patch.object(refresh_chain, "trial_open", return_value=(True, "ok")):
            with mock.patch.object(refresh_chain, "should_skip_fresh", return_value=False):
                result = refresh_chain.run(
                    now=et(2027, 1, 5, 12, 0), pull=lambda: called.append(1)
                )
        self.assertEqual(result, "ran")
        self.assertEqual(called, [1])


class TestWorkflowGuards(unittest.TestCase):
    def test_chain_workflow_has_one_switch_and_shared_concurrency(self):
        path = os.path.join(ROOT, ".github", "workflows", "chain.yml")
        with open(path) as f:
            text = f.read()
        self.assertIn('CHAIN_REFRESH_TRIAL: "on"', text)
        self.assertIn("CHAIN_TRIAL_UNTIL:", text)
        self.assertIn("group: data-update", text)
        self.assertIn("cancel-in-progress: false", text)
        self.assertIn("python engine/refresh_chain.py", text)
        self.assertIn("docs/data/levels.json docs/data/chain_compact.json", text)
        with open(os.path.join(ROOT, ".github", "workflows", "live.yml")) as f:
            live = f.read()
        with open(os.path.join(ROOT, ".github", "workflows", "update.yml")) as f:
            update = f.read()
        self.assertIn("group: data-update", live)
        self.assertIn("group: data-update", update)
        self.assertIn('cron: "*/5 * * * *"', live)


if __name__ == "__main__":
    unittest.main()
