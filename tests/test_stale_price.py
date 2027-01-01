"""Stale MNQ prices, CNBC fallbacks, kept sessions, and health-check failures."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))

import health  # noqa: E402
import live  # noqa: E402
import mnq_feed  # noqa: E402

ET = ZoneInfo("America/New_York")


def et(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=ET)


class TestFuturesHours(unittest.TestCase):
    def test_weekday_afternoon_is_open(self):
        self.assertTrue(mnq_feed.futures_open(et(2026, 12, 30, 14, 49)))

    def test_daily_halt_and_weekend_are_closed(self):
        self.assertFalse(mnq_feed.futures_open(et(2026, 12, 30, 17, 15)))
        self.assertFalse(mnq_feed.futures_open(et(2026, 12, 26, 12, 0)))
        self.assertTrue(mnq_feed.futures_open(et(2026, 12, 27, 18, 5)))


class TestCnbcParse(unittest.TestCase):
    def test_parse_quote_and_bars(self):
        quote = mnq_feed.parse_cnbc_quote({
            "FormattedQuoteResult": {
                "FormattedQuote": [{
                    "code": 0,
                    "last": "27,662.50",
                    "last_time": "2026-12-30T14:43:02.000-0500",
                    "previous_day_closing": "28,020.75",
                    "change": "-358.25",
                    "change_pct": "-1.28%",
                    "altSymbol": "NQH27",
                }]
            }
        })
        self.assertEqual(quote["price"], 27662.50)
        self.assertEqual(quote["prev"], 28020.75)
        self.assertEqual(quote["source"], "cnbc")
        self.assertEqual(quote["ts"], et(2026, 12, 30, 14, 43).replace(second=2))

    def test_cnbc_midnight_settlement_stamp_is_not_a_trade_time(self):
        quote = mnq_feed.parse_cnbc_quote({
            "FormattedQuoteResult": {
                "FormattedQuote": [{
                    "code": 0,
                    "last": "27,819.25",
                    "last_time": "2026-12-30T00:00:00.000-0500",
                    "last_timedate": "12:00 AM EST",
                    "settlePrice": "27819.25",
                    "previous_day_closing": "28,020.75",
                }]
            }
        })
        self.assertEqual(quote["price"], 27819.25)
        self.assertIsNone(quote["ts"])
        self.assertIsNone(mnq_feed.parse_cnbc_time("2026-12-30"))

        rows = mnq_feed.parse_cnbc_bars({
            "barData": {
                "priceBars": [{
                    "open": "27694.75",
                    "high": "27717.25",
                    "low": "27694.75",
                    "close": "27714.25",
                    "tradeTimeinMills": 1798660260000,
                }]
            }
        })
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["Close"], 27714.25)

    def test_best_quote_prefers_newer_cnbc_over_stale_yahoo(self):
        now = et(2026, 12, 30, 14, 49)
        yahoo = {"price": 27729.25, "source": "yahoo", "ts": et(2026, 12, 30, 14, 4)}

        def getter(url):
            return {
                "FormattedQuoteResult": {
                    "FormattedQuote": [{
                        "code": 0,
                        "last": "27,662.50",
                        "last_time": "2026-12-30T14:43:02.000-0500",
                        "previous_day_closing": "28,020.75",
                    }]
                }
            }

        picked = mnq_feed.best_quote(now=now, yahoo_quote=yahoo, getter=getter)
        self.assertEqual(picked["source"], "cnbc")
        self.assertEqual(picked["price"], 27662.50)


class TestKeepSessions(unittest.TestCase):
    def test_keeps_last_good_sessions_and_original_timestamp(self):
        out = {"sessions": [], "ok": {"prices": False}}
        prev = {
            "sessions": [{"label": "12:00 PM · Midday", "state": "Balanced", "text": "Quiet."}],
            "last_bar_et": "2026-12-30 12:54",
            "sessions_updated_et": "2026-12-30 12:54",
            "big_move": {"time": "Wed 12:40 PM", "points": -12.5, "possible": []},
            "updated_et": "2026-12-30 12:55",
        }
        self.assertTrue(live.keep_previous_sessions(out, prev))
        self.assertEqual(out["sessions"][0]["label"], "12:00 PM · Midday")
        self.assertEqual(out["last_bar_et"], "2026-12-30 12:54")
        self.assertEqual(out["sessions_updated_et"], "2026-12-30 12:54")
        self.assertTrue(out["sessions_kept"])
        self.assertEqual(out["big_move"]["points"], -12.5)

    def test_does_not_invent_sessions_when_none_exist(self):
        out = {"sessions": []}
        self.assertFalse(live.keep_previous_sessions(out, {"sessions": []}))
        self.assertEqual(out["sessions"], [])


class TestPriceHealth(unittest.TestCase):
    def test_fails_on_empty_sessions_during_trading(self):
        now = et(2026, 12, 30, 14, 49)
        live_data = {
            "updated_et": "2026-12-30 14:42",
            "sessions": [],
            "ok": {"prices": False, "headlines": True},
        }
        problems = health.check_prices(now, live=live_data, score={"updated_et": "2026-12-30 14:40"})
        self.assertTrue(any("empty sessions" in p for p in problems))
        self.assertTrue(any("ok.prices is false" in p for p in problems))

    def test_fails_on_stale_price_and_score(self):
        now = et(2026, 12, 30, 14, 49)
        live_data = {
            "sessions": [{"label": "12:00 PM · Midday"}],
            "ok": {"prices": True},
            "last_bar_et": "2026-12-30 14:04",
            "last_price": 27729.25,
            "last_price_et": "2026-12-30 14:04",
            "last_price_ts": et(2026, 12, 30, 14, 4).timestamp(),
        }
        problems = health.check_prices(
            now, live=live_data, score={"updated_et": "2026-12-30 11:01"}
        )
        self.assertTrue(any("session bars are stale" in p for p in problems))
        self.assertTrue(any("MNQ price is stale" in p for p in problems))
        self.assertTrue(any("score.json is stale" in p for p in problems))

    def test_passes_when_price_and_sessions_are_fresh(self):
        now = et(2026, 12, 30, 14, 49)
        live_data = {
            "sessions": [{"label": "12:00 PM · Midday"}],
            "ok": {"prices": True},
            "last_bar_et": "2026-12-30 14:47",
            "last_price": 27662.50,
            "last_price_et": "2026-12-30 14:43",
            "last_price_ts": et(2026, 12, 30, 14, 43).timestamp(),
        }
        self.assertEqual(
            health.check_prices(now, live=live_data, score={"updated_et": "2026-12-30 14:47"}),
            [],
        )

    def test_closed_market_does_not_require_fresh_sessions(self):
        now = et(2026, 12, 26, 12, 0)
        live_data = {"sessions": [], "ok": {"prices": False}}
        self.assertEqual(
            health.check_prices(now, live=live_data, score={"updated_et": "2026-12-24 12:59"}),
            [],
        )


def halt_snapshot():
    return {
        "sessions": [{"label": "3:00 PM · Close"}],
        "ok": {"prices": False, "headlines": True},
        "sessions_kept": True,
        "last_bar_et": "2026-12-30 16:59",
        "last_price": 27819.25,
        "last_price_et": "2026-12-30 00:00",
        "last_price_ts": et(2026, 12, 30, 0, 0).timestamp(),
        "last_price_source": "cnbc",
    }


class TestMarketHoursHealth(unittest.TestCase):
    def test_weekday_1800_after_halt_is_not_stale(self):
        now = et(2026, 12, 30, 18, 0)
        self.assertTrue(mnq_feed.futures_open(now))
        self.assertFalse(mnq_feed.freshness_required(now))
        problems = health.check_prices(
            now, live=halt_snapshot(), score={"updated_et": "2026-12-30 16:59"}
        )
        self.assertEqual(problems, [])

    def test_mid_session_stale_still_fails(self):
        now = et(2026, 12, 30, 14, 49)
        live_data = {
            "sessions": [{"label": "12:00 PM · Midday"}],
            "ok": {"prices": True},
            "last_bar_et": "2026-12-30 14:04",
            "last_price": 27729.25,
            "last_price_et": "2026-12-30 14:04",
            "last_price_ts": et(2026, 12, 30, 14, 4).timestamp(),
        }
        problems = health.check_prices(
            now, live=live_data, score={"updated_et": "2026-12-30 14:04"}
        )
        self.assertTrue(any("session bars are stale" in p for p in problems))
        self.assertTrue(any("MNQ price is stale" in p for p in problems))
        self.assertTrue(any("score.json is stale" in p for p in problems))

    def test_after_reopen_grace_stale_halt_bars_fail(self):
        now = et(2026, 12, 30, 18, 40)
        self.assertTrue(mnq_feed.freshness_required(now))
        live_data = halt_snapshot()
        live_data["last_price_et"] = "2026-12-30 16:59"
        live_data["last_price_ts"] = et(2026, 12, 30, 16, 59).timestamp()
        live_data["ok"] = {"prices": True}
        problems = health.check_prices(
            now, live=live_data, score={"updated_et": "2026-12-30 16:59"}
        )
        self.assertTrue(any("session bars are stale" in p for p in problems))
        self.assertTrue(any("score.json is stale" in p for p in problems))

    def test_saturday_does_not_fail_on_friday_close(self):
        now = et(2026, 12, 26, 12, 0)
        live_data = halt_snapshot()
        live_data["last_bar_et"] = "2026-12-24 12:59"
        problems = health.check_prices(
            now, live=live_data, score={"updated_et": "2026-12-24 12:59"}
        )
        self.assertEqual(problems, [])

    def test_christmas_holiday_does_not_fail_on_stale_prices(self):
        now = et(2026, 12, 25, 10, 0)
        self.assertFalse(mnq_feed.futures_open(now))
        live_data = halt_snapshot()
        live_data["last_bar_et"] = "2026-12-24 13:14"
        problems = health.check_prices(
            now, live=live_data, score={"updated_et": "2026-12-24 13:14"}
        )
        self.assertEqual(problems, [])

    def test_mlk_afternoon_halt_does_not_fail(self):
        now = et(2026, 1, 19, 14, 0)
        self.assertFalse(mnq_feed.futures_open(now))
        live_data = halt_snapshot()
        live_data["last_bar_et"] = "2026-01-19 12:59"
        live_data["last_price_et"] = "2026-01-19 12:59"
        live_data["last_price_ts"] = et(2026, 1, 19, 12, 59).timestamp()
        problems = health.check_prices(
            now, live=live_data, score={"updated_et": "2026-01-19 12:59"}
        )
        self.assertEqual(problems, [])

    def test_dst_spring_forward_sunday_reopen_grace(self):
        # 2026-03-08 is the US spring-forward Sunday. Globex still reopens 18:00 ET.
        now = et(2026, 3, 8, 18, 5)
        self.assertTrue(mnq_feed.futures_open(now))
        self.assertFalse(mnq_feed.freshness_required(now))
        live_data = halt_snapshot()
        live_data["last_bar_et"] = "2026-03-06 16:59"
        live_data["last_price_et"] = "2026-03-06 16:59"
        live_data["last_price_ts"] = et(2026, 3, 6, 16, 59).timestamp()
        problems = health.check_prices(
            now, live=live_data, score={"updated_et": "2026-03-06 16:59"}
        )
        self.assertEqual(problems, [])

    def test_dst_fall_back_sunday_reopen_grace(self):
        now = et(2026, 11, 1, 18, 5)
        self.assertTrue(mnq_feed.futures_open(now))
        self.assertFalse(mnq_feed.freshness_required(now))
        live_data = halt_snapshot()
        live_data["last_bar_et"] = "2026-10-30 16:59"
        live_data["last_price_et"] = "2026-10-30 16:59"
        live_data["last_price_ts"] = et(2026, 10, 30, 16, 59).timestamp()
        problems = health.check_prices(
            now, live=live_data, score={"updated_et": "2026-10-30 16:59"}
        )
        self.assertEqual(problems, [])

    def test_dst_weekday_stale_still_fails(self):
        now = et(2026, 3, 9, 14, 49)
        live_data = {
            "sessions": [{"label": "12:00 PM · Midday"}],
            "ok": {"prices": True},
            "last_bar_et": "2026-03-09 14:04",
            "last_price": 25000.0,
            "last_price_et": "2026-03-09 14:04",
            "last_price_ts": et(2026, 3, 9, 14, 4).timestamp(),
        }
        problems = health.check_prices(
            now, live=live_data, score={"updated_et": "2026-03-09 14:04"}
        )
        self.assertTrue(any("session bars are stale" in p for p in problems))

    def test_midnight_price_stamp_falls_back_to_bar_time_after_grace(self):
        now = et(2026, 12, 30, 18, 40)
        live_data = halt_snapshot()
        live_data["ok"] = {"prices": True}
        live_data["last_bar_et"] = "2026-12-30 18:38"
        live_data["last_price_et"] = "2026-12-30 00:00"
        live_data["last_price_ts"] = et(2026, 12, 30, 0, 0).timestamp()
        problems = health.check_prices(
            now, live=live_data, score={"updated_et": "2026-12-30 18:38"}
        )
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
