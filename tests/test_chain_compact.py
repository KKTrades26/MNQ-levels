"""Unit tests for compact options-chain export used by live 3D gamma."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import gex  # noqa: E402
import update_levels  # noqa: E402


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


class TestChainCompact(unittest.TestCase):
    def test_compact_has_required_fields_and_heatmap_buckets(self):
        opts = chain_for_days([0, 1, 2, 3, 7, 10, 17], spot=670.0)
        payload = update_levels.build_chain_compact(670.0, opts, 27800.0)
        for key in (
            "updated_et", "updated_utc", "qqq_spot", "mnq_spot", "ratio",
            "r", "expiry_buckets", "contracts",
        ):
            self.assertIn(key, payload)
        self.assertEqual(payload["r"], gex.RATE)
        self.assertAlmostEqual(payload["ratio"], 27800.0 / 670.0, places=5)
        data = update_levels.build(670.0, opts, 27800.0, "test")
        self.assertEqual(payload["expiry_buckets"], data["heatmap"]["expiries"])
        self.assertTrue(payload["contracts"])
        row = payload["contracts"][0]
        self.assertEqual(len(row), 6)
        self.assertGreater(row[3], 0)
        self.assertIn(row[4], (0, 1))
        self.assertGreaterEqual(row[5], 0)
        self.assertLess(row[5], len(payload["expiry_buckets"]))

    def test_filters_zero_oi_invalid_iv_and_placeholder_0dte(self):
        opts = chain_for_days([1, 7], spot=670.0)
        opts.append(opt(1, 670.0, 0.16, 0.0, True))
        opts.append(opt(1, 701.0, 0.0, 100.0, True))
        opts.append(opt(1, 702.0, 4.5, 100.0, False))
        opts += [opt(0, 650 + i, 0.25, 80, True) for i in range(20)]
        opts += [opt(0, 650 + i, 0.25, 80, False) for i in range(20)]
        _present, rows = update_levels.compact_contracts(670.0, opts)
        self.assertTrue(rows)
        for strike, T, iv, oi, is_call, bucket in rows:
            self.assertGreater(oi, 0)
            self.assertTrue(gex.IV_MIN < iv < gex.IV_MAX)
            self.assertFalse(gex.is_yahoo_placeholder_iv(iv) and T < 1.5 / 365.0)
        # Placeholder 0DTE rows must not survive.
        self.assertFalse(any(gex.is_yahoo_placeholder_iv(r[2]) for r in rows))
        kept_strikes = {r[0] for r in rows}
        self.assertNotIn(701.0, kept_strikes)
        self.assertNotIn(702.0, kept_strikes)

    def test_placeholder_0dte_keeps_heatmap_and_compact_buckets_aligned(self):
        opts = chain_for_days([1, 7], spot=670.0)
        opts += [opt(0, 650 + i, 0.25, 80, True) for i in range(20)]
        opts += [opt(0, 650 + i, 0.25, 80, False) for i in range(20)]
        data = update_levels.build(670.0, opts, 27800.0, "test")
        payload = update_levels.build_chain_compact(670.0, opts, 27800.0)
        present, rows = update_levels.compact_contracts(670.0, opts)
        self.assertEqual(data["zero_dte"]["status"], "placeholder")
        self.assertNotIn("0d", data["heatmap"]["expiries"])
        self.assertNotIn("0d", payload["expiry_buckets"])
        self.assertEqual(payload["expiry_buckets"], data["heatmap"]["expiries"])
        self.assertEqual(payload["expiry_buckets"], [b[0] for b in present])
        self.assertTrue(rows)
        for row in data["heatmap"]["rows"]:
            self.assertEqual(len(row["values"]), len(data["heatmap"]["expiries"]))
        for _strike, _T, _iv, _oi, _is_call, bucket in rows:
            self.assertGreaterEqual(bucket, 0)
            self.assertLess(bucket, len(payload["expiry_buckets"]))
        omitted = [o["bucket"] for o in data["heatmap"]["omitted"]]
        self.assertIn("0d", omitted)

    def test_levels_json_keys_stay_backward_compatible(self):
        opts = chain_for_days([1, 5, 12, 20], spot=670.0)
        data = update_levels.build(670.0, opts, 27800.0, "test")
        for key in (
            "generated_et", "qqq_price", "mnq_price", "ratio", "levels",
            "gamma_by_strike", "heatmap", "iv_by_expiry", "iv_surface",
            "greek_matrix", "bs_atm", "top_gex",
        ):
            self.assertIn(key, data)
        self.assertNotIn("contracts", data)
        self.assertNotIn("chain_compact", data)

    def test_write_compact_is_small_and_round_trips(self):
        opts = chain_for_days([0, 1, 2, 3, 7, 10, 17, 30], spot=680.0)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "chain_compact.json")
            payload = update_levels.write_chain_compact(680.0, opts, 28200.0, path=path)
            size = os.path.getsize(path)
            self.assertGreater(size, 1000)
            self.assertLess(size, 200_000)
            with open(path) as f:
                loaded = json.load(f)
            self.assertEqual(loaded["contracts"], payload["contracts"])
            self.assertEqual(loaded["expiry_buckets"], payload["expiry_buckets"])

    def test_compact_gex_matches_engine_at_snapshot_spot(self):
        opts = chain_for_days([1, 7, 15], spot=670.0)
        payload = update_levels.build_chain_compact(670.0, opts, 27800.0)
        present, rows = update_levels.compact_contracts(670.0, opts)
        engine = 0.0
        kept = []
        zdte = [o for o in opts if o["days"] == 0]
        skip = bool(zdte) and gex.iv_group_is_placeholder(zdte, spot=670.0)
        for o in opts:
            if skip and o["days"] == 0:
                continue
            if not (o["oi"] > 0):
                continue
            if not (gex.IV_MIN < o["iv"] < gex.IV_MAX):
                continue
            kept.append(o)
            engine += gex.gex_of(o, 670.0)
        compact = 0.0
        for strike, T, iv, oi, is_call, _bucket in rows:
            g = gex.gamma(670.0, strike, T, iv) * oi * gex.CONTRACT * 670.0 * 670.0 * 0.01
            compact += g if is_call else -g
        self.assertEqual(len(rows), len(kept))
        self.assertAlmostEqual(compact, engine, delta=max(1.0, abs(engine) * 1e-6))
        self.assertEqual(payload["expiry_buckets"], [b[0] for b in present])


if __name__ == "__main__":
    unittest.main()
