"""Unit tests for company news, daily bias, calendar holidays, and quote math."""
import os
import sys
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))

import bias  # noqa: E402
import companies  # noqa: E402
import econ  # noqa: E402
import live  # noqa: E402
import quotes  # noqa: E402

ET = ZoneInfo("America/New_York")


def et(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=ET)


def frame(pairs, col="Close"):
    idx = pd.to_datetime([p[0] for p in pairs])
    data = {col: [p[1] for p in pairs]}
    if col == "Close":
        data.update({"Open": data["Close"], "High": data["Close"], "Low": data["Close"]})
    return pd.DataFrame(data, index=idx)


class FakeTicker:
    def __init__(self, daily=None, intra_1m=None, intra_5m=None, fast_info=None, info=None, news=None):
        self._daily = daily
        self._intra_1m = intra_1m
        self._intra_5m = intra_5m
        self.fast_info = fast_info or {}
        self.info = info or {}
        self.news = news or []

    def history(self, period="5d", interval=None):
        if interval == "1m":
            return self._intra_1m
        if interval == "5m":
            return self._intra_5m
        return self._daily


class TestSessionChange(unittest.TestCase):
    def test_skipped_daily_bar_uses_previous_close_not_monday(self):
        # Wednesday vs Monday would be the bug. Tuesday close is the real previous close.
        daily = frame([
            ("2026-12-21", 141.45),  # Monday
            ("2026-12-23", 139.71),  # Wednesday; Tuesday bar missing
        ])
        intra = frame([
            ("2026-12-22 15:59", 134.87),
            ("2026-12-23 15:00", 139.71),
        ])
        t = FakeTicker(
            daily=daily,
            intra_1m=intra,
            fast_info={"last_price": 139.71, "previous_close": 134.87},
        )
        snap = quotes.session_change(t, now=et(2026, 12, 23, 15, 30))
        self.assertAlmostEqual(snap["prev"], 134.87)
        self.assertAlmostEqual(snap["chg_pct"], 3.59, places=2)
        monday_chg = (139.71 / 141.45 - 1) * 100
        self.assertAlmostEqual(monday_chg, -1.23, places=2)
        self.assertNotAlmostEqual(snap["chg_pct"], monday_chg, places=2)

    def test_nvda_audit_numbers(self):
        # NVDA showed -1.23% vs Monday; true day move was +3.59% vs Tuesday.
        daily = frame([
            ("2026-12-21", 141.45),
            ("2026-12-23", 139.71),
        ])
        t = FakeTicker(
            daily=daily,
            intra_5m=frame([("2026-12-22 15:55", 134.87), ("2026-12-23 14:00", 139.71)]),
            fast_info={"lastPrice": 139.71, "previousClose": 134.87},
        )
        snap = quotes.session_change(t, now=et(2026, 12, 23, 15, 0))
        self.assertAlmostEqual(snap["chg_pct"], 3.59, places=2)
        self.assertGreater(snap["chg_pct"], 0)

    def test_nan_daily_rows_are_dropped(self):
        daily = frame([
            ("2026-12-22", 200.0),
            ("2026-12-23", float("nan")),
        ])
        t = FakeTicker(
            daily=daily,
            intra_1m=frame([("2026-12-23 11:00", 205.5)]),
            fast_info={"last_price": 205.5, "previous_close": 200.0},
        )
        snap = quotes.session_change(t, now=et(2026, 12, 23, 11, 5))
        self.assertAlmostEqual(snap["price"], 205.5)
        self.assertAlmostEqual(snap["chg_pct"], 2.75, places=2)

    def test_stale_quote_prev_rebuilds_missing_session_from_intraday(self):
        daily = frame([
            ("2026-12-21", 100.0),
            ("2026-12-23", 103.59),
        ])
        t = FakeTicker(
            daily=daily,
            intra_5m=frame([("2026-12-22 15:55", 99.0)]),
            fast_info={"last_price": 103.59, "previous_close": 100.0},  # stale Monday
        )
        snap = quotes.session_change(t, now=et(2026, 12, 23, 16, 0))
        self.assertAlmostEqual(snap["prev"], 99.0)
        self.assertAlmostEqual(snap["chg_pct"], (103.59 / 99.0 - 1) * 100, places=2)


class TestCompanyNews(unittest.TestCase):
    def test_off_ticker_headlines_are_dropped(self):
        items = [
            {"title": "Is Too Much Of Your Money In Intel Stock?", "publisher": "Trefis"},
            {"title": "Micron earnings beat estimates", "publisher": "Reuters", "providerPublishTime": 1798051601},
            {"title": "Google Tackles a Hidden Threat to Its AI Ambitions", "publisher": "GuruFocus"},
            {"title": "ASML Reportedly Lobbying Congress", "publisher": "Stocktwits"},
        ]
        mu = companies.news_for(None, ticker="MU", name="Micron", items=items, n=3)
        titles = [n["title"] for n in mu]
        self.assertIn("Micron earnings beat estimates", titles)
        self.assertNotIn("Is Too Much Of Your Money In Intel Stock?", titles)
        self.assertTrue(mu[0]["published"])

        msft = companies.news_for(None, ticker="MSFT", name="Microsoft", items=items, n=3)
        self.assertNotIn("Google Tackles a Hidden Threat to Its AI Ambitions", [n["title"] for n in msft])

        aapl = companies.news_for(None, ticker="AAPL", name="Apple", items=items, n=3)
        self.assertNotIn("ASML Reportedly Lobbying Congress", [n["title"] for n in aapl])

    def test_headline_score_prefers_own_name(self):
        self.assertGreater(companies.headline_score("NVIDIA rallies on chip demand", "NVDA", "NVIDIA"), 0)
        self.assertLess(companies.headline_score("Intel stock is too concentrated", "MU", "Micron"), 0)
        self.assertLess(
            companies.headline_score(
                "Space Capital CEO: 10 predictions for the space economy in 2027",
                "SPCX",
                "Space Exploration Technologies Corp",
            ),
            5,
        )
        self.assertGreaterEqual(
            companies.headline_score("SpaceX files for a lunar internet license", "SPCX", "Space Exploration Technologies Corp"),
            5,
        )


class TestBiasFixes(unittest.TestCase):
    def test_vix_skipped_bar_is_not_two_day_change(self):
        vix = frame([
            ("2026-12-21", 17.0),
            ("2026-12-23", 15.9),
        ])
        ticker = FakeTicker(
            daily=vix,
            intra_5m=frame([("2026-12-22 16:00", 16.9), ("2026-12-23 15:00", 15.9)]),
            fast_info={"last_price": 15.9, "previous_close": 16.9},
        )
        lvl, ch = bias.vix_session(vix, ticker=ticker, now=et(2026, 12, 23, 15, 30))
        self.assertAlmostEqual(lvl, 15.9)
        two_day = (15.9 / 17.0 - 1) * 100
        self.assertNotAlmostEqual(ch, two_day, places=1)
        self.assertAlmostEqual(ch, (15.9 / 16.9 - 1) * 100, places=1)

    def test_same_day_morning_reports_stay_visible_after_two_hours(self):
        now = et(2026, 12, 23, 15, 0)
        pce = et(2026, 12, 23, 8, 30)
        self.assertTrue(bias.news_in_window(pce, now))
        yesterday = et(2026, 12, 22, 8, 30)
        self.assertFalse(bias.news_in_window(yesterday, now))
        later = et(2026, 12, 24, 10, 0)
        self.assertTrue(bias.news_in_window(later, now))

    def test_live_price_overrides_stale_levels_price(self):
        levels = {
            "generated_et": "2026-12-22 18:02",
            "mnq_price": 27822.5,
            "regime": "positive",
            "net_gex_billion": 0.35,
            "expected_move_mnq": 275,
            "levels": [
                {"name": "Call Wall", "mnq": 27856.18},
                {"name": "G-Flip", "mnq": 27774.27},
                {"name": "Put Wall", "mnq": 27440.41},
            ],
        }
        daily = frame([
            ("2026-12-%02d" % d, 27000 + d * 10) for d in range(16, 24)
        ])
        vix = frame([("2026-12-22", 16.9), ("2026-12-23", 15.9)])
        out = bias.build(levels, daily, vix, True, [], live_price=28064.5,
                         price_source="1m bars", now=et(2026, 12, 23, 15, 0))
        self.assertAlmostEqual(out["price"], 28064.5)
        self.assertEqual(out["price_source"], "1m bars")
        self.assertAlmostEqual(out["levels_price"], 27822.5)
        self.assertIn("pts", out["expect"])


class TestLiveFilters(unittest.TestCase):
    def test_junk_trump_posts_anywhere_in_text(self):
        self.assertTrue(live.junk_trump_post("RT: https://truthsocial.com/users/realDonaldTrump/statuses/1 View image"))
        self.assertTrue(live.junk_trump_post("View image"))
        self.assertFalse(live.junk_trump_post("Something something View image Quoted Donald J. Trump"))
        self.assertFalse(live.junk_trump_post("Clint Eastwood was fantastic and a great American patriot."))

    def test_yield_rise_is_not_bullish(self):
        self.assertEqual(
            live.sentiment("10-year Treasury yield rises above 5.03% as inflation remains elevated"),
            "bearish",
        )

    def test_lifestyle_ai_trip_is_not_a_market_headline(self):
        self.assertFalse(live.keyword_hit("How AI helped us plan our 55th anniversary trip to Italy"))
        self.assertTrue(live.keyword_hit("ASML plans lobbying push against U.S. AI chip bill that targeted Nvidia"))
        self.assertTrue(live.keyword_hit("10-year Treasury yield rises above 5.03% as inflation remains elevated"))


class TestCalendarHolidays(unittest.TestCase):
    def test_christmas_week_2026(self):
        rows = {(h["date"].isoformat(), h["kind"]): h for h in econ.us_market_holidays(2026)}
        self.assertIn(("2026-12-24", "early_close"), rows)
        self.assertIn("1:00 PM", rows[("2026-12-24", "early_close")]["note"])
        self.assertIn(("2026-12-25", "closed"), rows)
        self.assertIn(("2026-11-26", "closed"), rows)  # Thanksgiving 2026
        self.assertIn(("2026-11-27", "early_close"), rows)  # Black Friday

    def test_standard_closes_exist(self):
        names = {h["name"] for h in econ.us_market_holidays(2026)}
        for need in ("New Year's Day", "MLK Day", "Presidents' Day", "Good Friday",
                     "Memorial Day", "Juneteenth", "Independence Day", "Labor Day",
                     "Thanksgiving", "Christmas Day"):
            self.assertIn(need, names)

    def test_holiday_notices_include_christmas_eve_on_dec_23(self):
        notes = econ.holiday_notices(et(2026, 12, 23, 12, 0), days_back=1, days_ahead=10)
        labels = {(n["iso"], n["kind"]) for n in notes}
        self.assertIn(("2026-12-24", "early_close"), labels)
        self.assertIn(("2026-12-25", "closed"), labels)

    def test_same_minute_reports_share_the_five_minute_move(self):
        rows = [
            {"iso": "2026-12-23T08:30:00-05:00", "time": "8:30 AM", "title": "GDP"},
            {"iso": "2026-12-23T08:30:00-05:00", "time": "8:30 AM", "title": "Durable Goods"},
            {"iso": "2026-12-23T10:00:00-05:00", "time": "10:00 AM", "title": "Consumer Sentiment"},
        ]
        econ.mark_combined_releases(rows)
        self.assertTrue(rows[0]["combined_release"])
        self.assertTrue(rows[1]["combined_release"])
        self.assertIn("combined 8:30 AM release move", rows[0]["combined_note"])
        self.assertFalse(rows[2]["combined_release"])
        self.assertEqual(rows[2]["combined_note"], "")


if __name__ == "__main__":
    unittest.main()
