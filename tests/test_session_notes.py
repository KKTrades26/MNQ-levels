"""Last-session notes across the daily halt, weekends, and holidays."""
import json
import os
import sys
import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))

import health  # noqa: E402
import live  # noqa: E402
import mnq_feed  # noqa: E402

ET = ZoneInfo("America/New_York")
LEVELS = [
    {"name": "Call Wall", "mnq": 27810.0},
    {"name": "Put Wall", "mnq": 27340.0},
    {"name": "G-Flip", "mnq": 27712.0},
    {"name": "King", "mnq": 27396.0},
]


def et(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=ET)


def make_bars(start, end, price=27471.0, step_min=1):
    idx = []
    t = start
    while t <= end:
        if mnq_feed.futures_open(t):
            idx.append(t)
        t += timedelta(minutes=step_min)
    if not idx:
        idx = [start]
    n = len(idx)
    close = [price + (i % 7) for i in range(n)]
    return pd.DataFrame(
        {
            "Open": close,
            "High": [c + 2 for c in close],
            "Low": [c - 2 for c in close],
            "Close": close,
        },
        index=pd.DatetimeIndex(idx, tz=ET),
    )


def with_closed_prints(df, stamps, price=27471.0):
    extra = pd.DataFrame(
        {
            "Open": [price] * len(stamps),
            "High": [price] * len(stamps),
            "Low": [price] * len(stamps),
            "Close": [price] * len(stamps),
        },
        index=pd.DatetimeIndex(stamps, tz=ET),
    )
    out = pd.concat([df, extra]).sort_index()
    return out


def last_session_notes():
    return [
        {
            "label": "6:00 PM · Asia open",
            "state": "Balanced",
            "text": "Two-sided trade, no side in control.",
            "live": False,
            "open": 27810.5,
            "high": 27884.0,
            "low": 27696.5,
            "close": 27711.0,
        },
        {
            "label": "3:00 PM · Close",
            "state": "Balanced",
            "text": "Two-sided trade, no side in control.",
            "live": True,
            "open": 27439.0,
            "high": 27533.75,
            "low": 27402.5,
            "close": 27471.0,
        },
    ]


class TestClosedMarketBars(unittest.TestCase):
    def test_new_year_evening_does_not_reopen(self):
        self.assertTrue(mnq_feed.futures_open(et(2026, 12, 31, 16, 59)))
        self.assertFalse(mnq_feed.futures_open(et(2026, 12, 31, 17, 40)))
        self.assertFalse(mnq_feed.futures_open(et(2026, 12, 31, 18, 1)))
        self.assertFalse(mnq_feed.cme_evening_reopens(et(2026, 12, 31, 12, 0).date()))
        self.assertTrue(mnq_feed.futures_open(et(2026, 12, 30, 18, 1)))

    def test_session_bars_drop_halt_and_holiday_prints(self):
        df = make_bars(et(2026, 12, 31, 16, 50), et(2026, 12, 31, 16, 59))
        df = with_closed_prints(df, [et(2026, 12, 31, 17, 40), et(2026, 12, 31, 18, 1)])
        self.assertEqual(df.index[-1], et(2026, 12, 31, 18, 1))
        filtered = mnq_feed.session_bars(df)
        self.assertEqual(filtered.index[-1], et(2026, 12, 31, 16, 59))
        self.assertNotIn(et(2026, 12, 31, 17, 40), filtered.index)
        self.assertNotIn(et(2026, 12, 31, 18, 1), filtered.index)

    def test_holiday_quote_stamp_is_not_a_globex_print(self):
        quote = {"price": 27471.0, "ts": et(2026, 12, 31, 18, 1), "source": "cnbc"}
        self.assertFalse(mnq_feed.quote_in_session(quote))
        live_quote = {"price": 27471.0, "ts": et(2026, 12, 31, 16, 59), "source": "cnbc"}
        self.assertTrue(mnq_feed.quote_in_session(live_quote))


class TestLastSessionNotes(unittest.TestCase):
    def test_holiday_1801_bar_does_not_wipe_notes(self):
        raw = make_bars(et(2026, 12, 30, 18, 0), et(2026, 12, 31, 16, 59), step_min=1)
        raw = with_closed_prints(raw, [et(2026, 12, 31, 17, 40), et(2026, 12, 31, 18, 1)])
        df = mnq_feed.session_bars(raw)
        now = et(2026, 12, 31, 18, 55)
        prev = {
            "sessions": last_session_notes(),
            "last_bar_et": "2026-12-31 16:59",
            "sessions_updated_et": "2026-12-31 16:59",
            "big_move": {"time": "Thu 9:36 AM", "points": -95.5, "possible": []},
        }
        out = {"sessions": [], "ok": {"prices": True}}
        live.apply_session_notes(out, df, LEVELS, 208, now, prev, recover=lambda: None)
        self.assertGreaterEqual(len(out["sessions"]), 2)
        self.assertTrue(out["sessions_closed"])
        self.assertTrue(all(not s.get("live") for s in out["sessions"]))
        self.assertEqual(out["last_bar_et"], "2026-12-31 16:59")
        self.assertEqual(out["sessions"][-1]["label"], "3:00 PM · Close")

    def test_empty_saved_sessions_recover_from_git_or_rebuild(self):
        raw = make_bars(et(2026, 12, 30, 18, 0), et(2026, 12, 31, 16, 59), step_min=1)
        raw = with_closed_prints(raw, [et(2026, 12, 31, 18, 1)])
        df = mnq_feed.session_bars(raw)
        recovered = {
            "sessions": last_session_notes(),
            "last_bar_et": "2026-12-31 17:40",
            "big_move": {"time": "Thu 9:36 AM", "points": -95.5, "possible": []},
        }
        out = {"sessions": []}
        live.apply_session_notes(
            out, df, LEVELS, 208, et(2026, 12, 31, 18, 55), {"sessions": []}, recover=lambda: recovered
        )
        self.assertEqual(len(out["sessions"]), 2)
        self.assertTrue(out["sessions_closed"])
        self.assertTrue(all(not s.get("live") for s in out["sessions"]))
        self.assertEqual(out["last_bar_et"], "2026-12-31 16:59")
        self.assertEqual(out["big_move"]["points"], -95.5)

        rebuilt = {"sessions": []}
        live.apply_session_notes(
            rebuilt, df, LEVELS, 208, et(2026, 12, 31, 18, 55), {"sessions": []}, recover=lambda: None
        )
        self.assertTrue(rebuilt["sessions"])
        self.assertTrue(rebuilt["sessions_closed"])
        self.assertTrue(all(not s.get("live") for s in rebuilt["sessions"]))
        self.assertEqual(rebuilt["last_bar_et"], "2026-12-31 16:59")

    def test_daily_halt_keeps_last_session_and_is_not_live(self):
        df = make_bars(et(2026, 12, 30, 18, 0), et(2026, 12, 30, 16, 59), step_min=5)
        # Wednesday halt after Tuesday evening open: use Thursday? 2026-12-30 is Wednesday.
        df = make_bars(et(2026, 12, 29, 18, 0), et(2026, 12, 30, 16, 59), step_min=5)
        out = {"sessions": []}
        live.apply_session_notes(
            out,
            df,
            LEVELS,
            208,
            et(2026, 12, 30, 17, 30),
            {"sessions": last_session_notes()},
            recover=lambda: None,
        )
        self.assertTrue(out["sessions_closed"])
        self.assertTrue(all(not s.get("live") for s in out["sessions"]))
        self.assertEqual(out["sessions"][0]["label"], "6:00 PM · Asia open")

    def test_weekend_keeps_friday_session(self):
        df = make_bars(et(2026, 12, 31, 9, 30), et(2026, 12, 31, 16, 59), step_min=5)
        out = {"sessions": []}
        live.apply_session_notes(
            out,
            df,
            LEVELS,
            208,
            et(2027, 1, 2, 12, 0),
            {"sessions": last_session_notes()},
            recover=lambda: None,
        )
        self.assertTrue(out["sessions_closed"])
        self.assertTrue(all(not s.get("live") for s in out["sessions"]))

    def test_real_reopen_starts_a_new_session(self):
        df = make_bars(et(2026, 12, 30, 18, 0), et(2026, 12, 30, 18, 20), step_min=1)
        now = et(2026, 12, 30, 18, 20)
        self.assertTrue(mnq_feed.futures_open(now))
        self.assertFalse(live.showing_last_session(now, df.index[-1].to_pydatetime()))
        notes = live.sessions(df, LEVELS, 208, df.index[-1], mark_closed=False)
        self.assertTrue(notes)
        self.assertEqual(notes[0]["label"], "6:00 PM · Asia open")
        self.assertTrue(notes[0]["live"])

    def test_successful_price_path_does_not_overwrite_with_empty_sessions(self):
        raw = make_bars(et(2026, 12, 30, 18, 0), et(2026, 12, 31, 16, 59), step_min=1)
        raw = with_closed_prints(raw, [et(2026, 12, 31, 17, 40), et(2026, 12, 31, 18, 1)])
        prev = {
            "sessions": last_session_notes(),
            "headlines": [{"title": "Fed holds rates", "source": "CNBC", "link": "https://www.cnbc.com", "ts": 1}],
            "trump": [],
            "last_bar_et": "2026-12-31 16:59",
        }
        out = live.run(
            {"levels": LEVELS, "expected_move_mnq": 208},
            now=et(2026, 12, 31, 18, 55),
            bars=raw,
            bar_source="cnbc",
            prev=prev,
            quote={"price": 27471.0, "ts": et(2026, 12, 31, 18, 1), "source": "cnbc"},
            recover=lambda: None,
            fetch_news=False,
            write=False,
        )
        self.assertTrue(out["ok"]["prices"])
        self.assertTrue(out["sessions"])
        self.assertTrue(out["sessions_closed"])
        self.assertFalse(out["sessions_kept"] and not out["sessions"])
        self.assertTrue(all(not s.get("live") for s in out["sessions"]))
        self.assertEqual(out["last_bar_et"], "2026-12-31 16:59")
        self.assertEqual(out["last_price_et"], "2026-12-31 16:59")
        self.assertEqual(out["last_price"], 27471.0)
        self.assertEqual(out["headlines"][0]["title"], "Fed holds rates")

    def test_git_history_still_has_the_dec_31_notes(self):
        recovered = live.sessions_from_git()
        self.assertIsNotNone(recovered)
        self.assertTrue(recovered.get("sessions"))
        labels = [s.get("label") for s in recovered["sessions"]]
        self.assertIn("3:00 PM · Close", labels)


class TestClosedMarketHealth(unittest.TestCase):
    def test_holiday_empty_sessions_and_1801_stamp_fail(self):
        now = et(2026, 12, 31, 18, 55)
        live_data = {
            "sessions": [],
            "ok": {"prices": True},
            "sessions_kept": False,
            "last_bar_et": "2026-12-31 18:01",
            "last_price": 27471.0,
            "last_price_et": "2026-12-31 18:01",
            "last_price_ts": et(2026, 12, 31, 18, 1).timestamp(),
        }
        problems = health.check_prices(
            now, live=live_data, score={"updated_et": "2026-12-31 18:01"}
        )
        self.assertTrue(any("empty sessions" in p for p in problems))
        self.assertTrue(any("outside Globex hours" in p for p in problems))

    def test_closed_last_session_snapshot_passes(self):
        now = et(2026, 12, 31, 18, 55)
        live_data = {
            "sessions": last_session_notes(),
            "sessions_closed": True,
            "ok": {"prices": True},
            "last_bar_et": "2026-12-31 16:59",
            "last_price": 27471.0,
            "last_price_et": "2026-12-31 16:59",
            "last_price_ts": et(2026, 12, 31, 16, 59).timestamp(),
        }
        live_data["sessions"] = live.closed_session_notes(live_data["sessions"])
        problems = health.check_prices(
            now, live=live_data, score={"updated_et": "2026-12-31 16:59"}
        )
        self.assertEqual(problems, [])


class TestScoreHolidayWindow(unittest.TestCase):
    def test_score_skips_halt_and_holiday_snapshots(self):
        import score
        raw = make_bars(et(2026, 12, 31, 9, 30), et(2026, 12, 31, 16, 59), step_min=1)
        raw = with_closed_prints(raw, [et(2026, 12, 31, 17, 40), et(2026, 12, 31, 18, 1)])
        df = mnq_feed.session_bars(raw)
        score_path = os.path.join(ROOT, "docs", "data", "score.json")
        with open(score_path, encoding="utf-8") as fh:
            before = fh.read()
        prev = json.loads(before)
        try:
            out = score.run(df, df.index[-1].to_pydatetime(), prev)
        finally:
            with open(score_path, "w", encoding="utf-8") as fh:
                fh.write(before)
        starts = [w["start"] for w in out["windows"]]
        self.assertNotIn("2026-12-31 17:28", starts)
        self.assertNotIn("2026-12-31 18:04", starts)
        self.assertEqual(out["updated_et"], "2026-12-31 16:59")
        self.assertTrue(any(s.startswith("2026-12-31 07:02") for s in starts))


class TestBiasLastSessionLabel(unittest.TestCase):
    def test_bias_page_labels_closed_notes_as_last_session(self):
        with open(os.path.join(ROOT, "docs", "bias.html"), encoding="utf-8") as fh:
            html = fh.read()
        self.assertIn("sessions_closed", html)
        self.assertIn("Last session", html)
        self.assertIn("not live", html)
        self.assertIn("x.live&&!closed", html)


if __name__ == "__main__":
    unittest.main()
