"""Unit tests for the GEX audit fixes."""
import math
import os
import sys
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import gex  # noqa: E402

ET = ZoneInfo("America/New_York")


def et(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=ET)


class FakeTicker:
    def __init__(self, daily=None, intra_1m=None, intra_5m=None, fast_info=None, info=None, options=None, chains=None):
        self._daily = daily
        self._intra_1m = intra_1m
        self._intra_5m = intra_5m
        self.fast_info = fast_info or {}
        self.info = info or {}
        self.options = options or []
        self._chains = chains or {}

    def history(self, period="5d", interval=None):
        if interval == "1m":
            return self._intra_1m
        if interval == "5m":
            return self._intra_5m
        return self._daily

    def option_chain(self, exp):
        return self._chains[exp]


def closes(pairs):
    idx = pd.to_datetime([p[0] for p in pairs])
    return pd.DataFrame({"Close": [p[1] for p in pairs]}, index=idx)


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


class Chain:
    def __init__(self, calls, puts):
        self.calls = calls
        self.puts = puts


class TestSpotFallback(unittest.TestCase):
    def test_nan_daily_close_falls_back_to_intraday(self):
        daily = closes([
            ("2026-12-21", 670.0),
            ("2026-12-22", float("nan")),
        ])
        intra = closes([
            ("2026-12-22 15:59", 669.19),
        ])
        t = FakeTicker(daily=daily, intra_1m=intra)
        px, src = gex.fetch_spot(t, now=et(2026, 12, 22, 18, 2))
        self.assertAlmostEqual(px, 669.19)
        self.assertIn("1m", src)

    def test_missing_daily_session_uses_five_minute_bars(self):
        # Yahoo hole: 2026-12-21 then 2026-12-23, no 2026-12-22 bar.
        daily = closes([
            ("2026-12-21", 677.99),
            ("2026-12-23", 675.72),
        ])
        intra5 = closes([
            ("2026-12-22 15:55", 669.05),
        ])
        t = FakeTicker(daily=daily, intra_1m=closes([("2026-12-23 10:00", float("nan"))]), intra_5m=intra5)
        # 06:30 ET on the 23rd still belongs to the 22nd session; daily skipped that bar.
        px, src = gex.fetch_spot(t, now=et(2026, 12, 23, 6, 30))
        self.assertAlmostEqual(px, 669.05)
        self.assertIn("5m", src)

    def test_quote_fallback_when_bars_are_nan(self):
        daily = closes([("2026-12-22", float("nan"))])
        t = FakeTicker(
            daily=daily,
            intra_1m=closes([("2026-12-22 10:00", float("nan"))]),
            intra_5m=closes([("2026-12-22 10:00", float("nan"))]),
            fast_info={"last_price": 671.25},
        )
        px, src = gex.fetch_spot(t, now=et(2026, 12, 22, 11, 0))
        self.assertAlmostEqual(px, 671.25)
        self.assertIn("fast_info", src)

    def test_info_and_last_valid_close(self):
        daily = closes([
            ("2026-12-21", 677.99),
            ("2026-12-22", float("nan")),
        ])
        t = FakeTicker(
            daily=daily,
            intra_1m=None,
            intra_5m=None,
            fast_info={},
            info={"regularMarketPrice": float("nan"), "previousClose": 677.99},
        )
        px, src = gex.fetch_spot(t, now=et(2026, 12, 22, 18, 0))
        self.assertAlmostEqual(px, 677.99)
        self.assertTrue("info" in src or "daily" in src)

    def test_all_nan_raises_instead_of_returning_nan(self):
        daily = closes([("2026-12-22", float("nan"))])
        t = FakeTicker(daily=daily, intra_1m=daily, intra_5m=daily, fast_info={"last_price": float("nan")}, info={})
        with self.assertRaises(gex.SpotUnavailable):
            gex.fetch_spot(t, now=et(2026, 12, 22, 18, 0))

    def test_finite_price_rejects_nan(self):
        self.assertIsNone(gex.finite_price(float("nan")))
        self.assertIsNone(gex.finite_price(None))
        self.assertEqual(gex.finite_price("669.19"), 669.19)


class TestJunkSnapshot(unittest.TestCase):
    def _opts(self, iv, days_list=(0, 1, 2, 7), spot=670.0):
        opts = []
        for d in days_list:
            for k in range(int(spot) - 10, int(spot) + 11):
                for is_call in (True, False):
                    opts.append({
                        "call": is_call,
                        "strike": float(k),
                        "T": max(d, 1) / 365.0,
                        "days": d,
                        "iv": iv(k, d, is_call) if callable(iv) else iv,
                        "oi": 200.0,
                    })
        return opts

    def test_flat_premarket_iv_is_rejected(self):
        opts = self._opts(0.063)
        ok, reason = gex.snapshot_quality(670.0, opts)
        self.assertFalse(ok)
        self.assertIn("flat", reason)

    def test_dispersed_smile_is_accepted(self):
        def iv(k, d, is_call):
            return 0.14 + 0.002 * abs(k - 670) + 0.01 * d + (0.005 if not is_call else 0)
        opts = self._opts(iv)
        ok, reason = gex.snapshot_quality(670.0, opts)
        self.assertTrue(ok, reason)

    def test_load_yahoo_rejects_flat_chain_and_keeps_going(self):
        spot = 670.0
        flat_calls = make_chain(spot, lambda k: 0.063)
        flat_puts = make_chain(spot, lambda k: 0.063)
        daily = closes([("2026-12-22", spot)])
        ticker = FakeTicker(
            daily=daily,
            options=["2026-12-23", "2026-12-24", "2026-12-26"],
            chains={
                "2026-12-23": Chain(flat_calls, flat_puts),
                "2026-12-24": Chain(flat_calls, flat_puts),
                "2026-12-26": Chain(flat_calls, flat_puts),
            },
        )
        with self.assertRaises(gex.SnapshotRejected) as ctx:
            gex.load_yahoo(now=et(2026, 12, 22, 7, 3), ticker=ticker)
        self.assertIn("flat", str(ctx.exception).lower())


class TestZeroDte(unittest.TestCase):
    def test_uses_new_york_date_not_utc_rollover(self):
        # 20:00 ET on 23 Dec is already 24 Dec in UTC.
        now = et(2026, 12, 23, 20, 0)
        clock = gex.contract_clock(datetime(2026, 12, 24).date(), now)
        self.assertIsNotNone(clock)
        days, T = clock
        self.assertEqual(days, 1)
        self.assertGreater(T, 0.5 / 365.0)

    def test_excludes_expired_0dte_after_qqq_option_close(self):
        exp = datetime(2026, 12, 23).date()
        self.assertIsNotNone(gex.contract_clock(exp, et(2026, 12, 23, 16, 0)))
        self.assertIsNone(gex.contract_clock(exp, et(2026, 12, 23, 16, 15)))
        self.assertIsNone(gex.contract_clock(exp, et(2026, 12, 23, 18, 2)))

    def test_0dte_t_uses_remaining_hours_not_half_day_floor(self):
        exp = datetime(2026, 12, 23).date()
        days, T = gex.contract_clock(exp, et(2026, 12, 23, 15, 0))
        self.assertEqual(days, 0)
        hours = 1.25  # 15:00 -> 16:15
        expect = hours / (365.0 * 24.0)
        self.assertAlmostEqual(T, expect, places=8)
        self.assertLess(T, 0.5 / 365.0)
        # Last minute still has a tiny floor so Black-Scholes does not divide by zero.
        days, Tclose = gex.contract_clock(exp, et(2026, 12, 23, 16, 14))
        self.assertGreaterEqual(Tclose, gex.MIN_T_SECONDS / gex.SECONDS_PER_YEAR)
        g = gex.gamma(670.0, 670.0, Tclose, 0.12)
        self.assertTrue(math.isfinite(g))

    def test_low_0dte_iv_kept_symmetrically(self):
        spot, T = 670.0, 1.25 / (365.0 * 24.0)
        calls = [{
            "strike": 670.0, "impliedVolatility": 0.034, "openInterest": 500,
            "bid": 0.8, "ask": 0.9, "lastPrice": 0.85,
        }]
        puts = [{
            "strike": 670.0, "impliedVolatility": 0.053, "openInterest": 500,
            "bid": 0.8, "ask": 0.9, "lastPrice": 0.85,
        }]
        resolved, _ = gex.resolve_chain_iv(
            gex._collect_side(option_frame(calls), True),
            gex._collect_side(option_frame(puts), False),
            spot, T,
        )
        sides = {(r["call"], round(r["iv"], 3)) for r in resolved}
        self.assertIn((True, 0.034), sides)
        self.assertIn((False, 0.053), sides)

    def test_missing_call_iv_falls_back_instead_of_dropping_one_side(self):
        spot, T = 670.0, 1.25 / (365.0 * 24.0)
        calls = [{
            "strike": 670.0, "impliedVolatility": float("nan"), "openInterest": 500,
            "bid": 0.80, "ask": 0.90, "lastPrice": 0.85,
        }]
        puts = [{
            "strike": 670.0, "impliedVolatility": 0.053, "openInterest": 500,
            "bid": 0.80, "ask": 0.90, "lastPrice": 0.85,
        }]
        resolved, _ = gex.resolve_chain_iv(
            gex._collect_side(option_frame(calls), True),
            gex._collect_side(option_frame(puts), False),
            spot, T,
        )
        calls_kept = [r for r in resolved if r["call"]]
        puts_kept = [r for r in resolved if not r["call"]]
        self.assertEqual(len(calls_kept), 1)
        self.assertEqual(len(puts_kept), 1)
        self.assertGreater(calls_kept[0]["iv"], gex.IV_MIN)

    def test_load_yahoo_drops_0dte_after_close(self):
        spot = 670.0
        def smile(k):
            return 0.15 + 0.002 * abs(k - spot)
        calls = make_chain(spot, smile)
        puts = make_chain(spot, lambda k: smile(k) + 0.01)
        ticker = FakeTicker(
            daily=closes([("2026-12-23", spot)]),
            options=["2026-12-23", "2026-12-24"],
            chains={
                "2026-12-23": Chain(calls, puts),
                "2026-12-24": Chain(calls, puts),
            },
        )
        _, opts = gex.load_yahoo(now=et(2026, 12, 23, 18, 2), ticker=ticker)
        self.assertTrue(opts)
        self.assertTrue(all(o["days"] >= 1 for o in opts))


class TestHistoryCleanup(unittest.TestCase):
    def test_junk_premarket_history_row_is_gone(self):
        import json
        path = os.path.join(ROOT, "docs", "data", "history.json")
        with open(path) as f:
            hist = json.load(f)
        stamps = [h.get("generated_et") for h in hist]
        self.assertNotIn("2026-12-22 07:03", stamps)
        walls = [lvl["mnq"] for h in hist for lvl in h["levels"] if lvl["name"] == "Call Wall"]
        self.assertNotIn(29931.15, walls)


if __name__ == "__main__":
    unittest.main()
