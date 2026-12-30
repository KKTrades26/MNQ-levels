"""Calendar merge, news health, headline filters, and Trump post filters."""
import os
import sys
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))

import econ  # noqa: E402
import health  # noqa: E402
import live  # noqa: E402

ET = ZoneInfo("America/New_York")


def et(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=ET)


class TestCalendarMerge(unittest.TestCase):
    def test_fomc_minutes_from_ff_fill_tradingview_gap(self):
        tv = [{
            "dt": et(2026, 12, 30, 10, 30),
            "title": "Crude Oil Inventories",
            "impact": "Medium",
            "actual": None, "forecast": None, "previous": "0.8M", "unit": "", "scale": "",
        }]
        ff = [{
            "dt": et(2026, 12, 30, 14, 0),
            "title": "FOMC Meeting Minutes",
            "impact": "High",
            "actual": None, "forecast": None, "previous": None, "unit": "", "scale": "",
        }]
        merged = econ.merge_events(tv, ff)
        titles = [e["title"] for e in merged]
        self.assertIn("FOMC Meeting Minutes", titles)
        fomc = next(e for e in merged if "FOMC" in e["title"])
        self.assertEqual(fomc["impact"], "High")
        self.assertEqual(fomc["dt"], et(2026, 12, 30, 14, 0))

    def test_dedupes_same_time_and_similar_title(self):
        tv = [{
            "dt": et(2026, 12, 30, 14, 0),
            "title": "FOMC Minutes",
            "impact": "High",
            "actual": None, "forecast": "", "previous": "", "unit": "", "scale": "",
        }]
        ff = [{
            "dt": et(2026, 12, 30, 14, 0),
            "title": "FOMC Meeting Minutes",
            "impact": "High",
            "actual": None, "forecast": None, "previous": None, "unit": "", "scale": "",
        }]
        merged = econ.merge_events(tv, ff)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["title"], "FOMC Minutes")

    def test_calendar_covers_detects_missing_high_event(self):
        rows = [{"iso": "2026-12-30T10:30:00-05:00", "title": "Crude Oil Inventories"}]
        needed = [{"dt": et(2026, 12, 30, 14, 0), "title": "FOMC Meeting Minutes"}]
        missing = econ.calendar_covers(rows, needed)
        self.assertEqual(len(missing), 1)
        covered = econ.calendar_covers(
            rows + [{"iso": "2026-12-30T14:00:00-05:00", "title": "FOMC Meeting Minutes"}],
            needed,
        )
        self.assertEqual(covered, [])


class TestHealth(unittest.TestCase):
    def test_health_fails_when_fomc_missing(self):
        now = et(2026, 12, 29, 10, 0)
        cal = {
            "updated_et": "2026-12-29 09:55",
            "events": [{"iso": "2026-12-30T10:30:00-05:00", "title": "Crude Oil Inventories", "impact": "Low"}],
        }
        ff = [{"dt": et(2026, 12, 30, 14, 0), "title": "FOMC Meeting Minutes", "impact": "High"}]
        problems = health.check_calendar(now, ff_events=ff, calendar=cal)
        self.assertTrue(any("FOMC Meeting Minutes" in p for p in problems))

    def test_health_fails_when_news_is_stale(self):
        now = et(2026, 12, 28, 21, 12)
        live_data = {"updated_et": "2026-12-28 19:36", "ok": {"headlines": True, "feeds": {"CNBC": True}}}
        problems = health.check_news(now, live=live_data, max_age_min=20)
        self.assertTrue(any("stale" in p for p in problems))

    def test_ff_cache_avoids_repeat_fetches(self):
        now = et(2026, 12, 29, 10, 0)
        calls = []

        def fake_get(url, hdr=None):
            calls.append(url)
            if url.endswith("thisweek.json"):
                return [{
                    "title": "FOMC Meeting Minutes",
                    "country": "USD",
                    "date": "2026-12-30T14:00:00-05:00",
                    "impact": "High",
                    "forecast": "",
                    "previous": "",
                }]
            raise RuntimeError("nextweek missing")

        econ._FF_MEM = None
        old_cache = econ.FF_CACHE
        old_get = econ.get
        tmp = os.path.join(ROOT, "tests", "_ff_cache_test.json")
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
            econ.FF_CACHE = tmp
            econ.get = fake_get
            first = econ.fetch_ff_high(now)
            second = econ.fetch_ff_high(now)
            self.assertEqual(len(first), 1)
            self.assertEqual(first[0]["title"], "FOMC Meeting Minutes")
            self.assertEqual(second[0]["title"], first[0]["title"])
            self.assertEqual(calls.count(econ.FF_FEEDS[0]), 1)
        finally:
            econ.get = old_get
            econ.FF_CACHE = old_cache
            econ._FF_MEM = None
            if os.path.exists(tmp):
                os.remove(tmp)

    def test_health_ok_when_fresh_and_complete(self):
        now = et(2026, 12, 29, 10, 0)
        cal = {
            "updated_et": "2026-12-29 09:55",
            "events": [{"iso": "2026-12-30T14:00:00-05:00", "title": "FOMC Meeting Minutes", "impact": "High"}],
        }
        ff = [{"dt": et(2026, 12, 30, 14, 0), "title": "FOMC Meeting Minutes", "impact": "High"}]
        self.assertEqual(health.check_calendar(now, ff_events=ff, calendar=cal), [])
        live_data = {"updated_et": "2026-12-29 09:55", "ok": {"headlines": True, "feeds": {"CNBC": True}}}
        self.assertEqual(health.check_news(now, live=live_data), [])


class TestLiveNewsFilters(unittest.TestCase):
    def test_cuba_strike_headline_is_kept(self):
        self.assertTrue(live.keyword_hit("American Airlines pauses Cuba flights until at least Jan. 2, following post-attack ban by FAA"))
        self.assertTrue(live.keyword_hit("U.S. strikes on Cuba disrupted flights. What travel insurance may cover"))
        self.assertTrue(live.keyword_hit("Lawmakers recoil from potential war with Cuba, as Trump intensifies threats"))

    def test_similar_headlines_dedupe(self):
        self.assertTrue(live.similar_headline(
            "Trump says Cuba posed a direct threat after U.S. attacks island",
            "Trump says Cuba posed a direct threat after US attacks island",
        ))

    def test_dogs_of_the_dow_is_dropped(self):
        self.assertFalse(live.us_market_story(
            "The 'Dogs of the Dow' have lagged the S&P 500 for years. This blue-chip strategy does better."
        ))
        self.assertTrue(live.us_market_story(
            "Trump says Cuba posed a direct threat to our homeland after U.S. attacks island"
        ))
        self.assertFalse(live.us_market_story("Hasina's foiled homecoming tests India's gamble on Bangladesh"))
        self.assertFalse(live.us_market_story("Young American families are moving to these affordable places with good jobs"))
        self.assertFalse(live.us_market_story("U.S. investors double down on domestic prediction markets after regulatory losses in India"))

    def test_plain_summary_cuba_headline(self):
        title = "Trump says Cuba posed a direct threat to our homeland after U.S. attacks island"
        summary = live.plain_summary(title)
        self.assertIn("Cuba", summary)
        self.assertNotIn("US attacked Cuba", summary)
        self.assertEqual(live.summary_quality_problems(summary, title), [])

    def test_google_source_split(self):
        title, src = live.split_google_source(
            "Trump says Federal Reserve is the biggest enemy of the US - ABC News",
            "Google News",
        )
        self.assertEqual(src, "ABC News")
        self.assertIn("Federal Reserve", title)
        title, src = live.split_google_source(
            "Trump says Federal Reserve is the biggest enemy of the US - ABC News - Breaking News, Latest News and Videos",
            "Google News",
        )
        self.assertEqual(src, "ABC News")

    def test_motley_fool_checkmate_headline_is_dropped(self):
        title = 'Did Anthropic Just Say "Checkmate" to Nvidia?'
        self.assertFalse(live.us_market_story(title, "The Motley Fool"))
        self.assertTrue(live.opinion_source("The Motley Fool"))
        self.assertTrue(live.clickbait_headline(title))

    def test_clickbait_patterns_are_dropped(self):
        self.assertFalse(live.us_market_story(
            "Two Fed hikes, then a surprise cut? Here's Goldman Sachs's new 2027 playbook.",
            "MarketWatch",
        ))
        self.assertFalse(live.us_market_story(
            "Stocks are hit with a double-whammy — plus, our Anthropic investment case",
            "CNBC",
            "https://www.cnbc.com/investingclub/2026/12/28/stocks-are-hit-with-a-double-whammy-plus-our-anthropic-investment-case.html",
        ))
        self.assertFalse(live.us_market_story(
            "From AI bets to oil shocks: Turbulent 2026 in six charts",
            "CNBC",
        ))
        self.assertFalse(live.us_market_story("Should you buy Nvidia after the chip selloff?", "Zacks"))
        self.assertFalse(live.us_market_story("Here's why Tesla is a buy after earnings", "InvestorPlace"))
        self.assertFalse(live.us_market_story("Nvidia earnings preview: 5 stocks to watch", "Benzinga"))
        self.assertFalse(live.us_market_story("Why Apple looks cheap versus the Nasdaq", "Seeking Alpha"))

    def test_hard_us_market_news_from_2026_12_28_is_kept(self):
        keep = [
            ("Trump says Federal Reserve is the 'biggest and most dangerous enemy' of the US", "ABC News"),
            ("Dow, S&P 500 and Nasdaq end lower as bill to curb chip exports hurts tech stocks", "MarketWatch"),
            ("Gold slides over 1% as strong dollar, Fed hike bets weigh", "Reuters"),
            ("American Airlines pauses Cuba flights until at least Jan. 2, following post-attack ban by FAA", "CNBC"),
        ]
        for title, source in keep:
            self.assertTrue(live.us_market_story(title, source), title)
        self.assertFalse(live.us_market_story("Why has the US struck Cuba and what do we know so far?", "BBC"))
        self.assertFalse(live.us_market_story(
            "Not just chips: How new controls on China exports could hit the broader AI trade",
            "MarketWatch",
        ))

    def test_existing_summaries_stay_for_kept_news(self):
        kept = [
            "Trump says Federal Reserve is the 'biggest and most dangerous enemy' of the US",
            "Dow, S&P 500 and Nasdaq end lower as bill to curb chip exports hurts tech stocks",
            "American Airlines pauses Cuba flights until at least Jan. 2, following post-attack ban by FAA",
        ]
        for title in kept:
            summary = live.plain_summary(title)
            self.assertTrue(summary)
            self.assertEqual(live.summary_quality_problems(summary, title), [], title)
            self.assertNotIn(summary, (
                "US attacked Cuba",
                "Trump attacked the Fed",
                "US stocks fell",
                "US chip export fight with China",
            ))

    def test_duplicate_headlines_collapse_on_near_identical_summary(self):
        items = [
            {
                "title": "Trump says Federal Reserve is the 'biggest and most dangerous enemy' of the US",
                "summary": "Trump attacked the Fed",
                "ts": 2,
            },
            {
                "title": "Trump says Federal Reserve is the biggest and most dangerous enemy of the US",
                "summary": "Trump attacked the Fed",
                "ts": 1,
            },
        ]
        out = live.dedupe_items(items, "title", 12)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["ts"], 2)


class TestTrumpMarketPosts(unittest.TestCase):
    CUBA = (
        "The attack on Cuba was very popular within the United States, especially among the "
        "Hispanic Community. Emmanuel Macron, soon to be the former President of France, which "
        "has absolutely nothing to do with Cuba, and never will, was against the strike."
    )
    LEGAL = (
        "Trump Scores Legal Victory Against New York Times, Judge Allows Key Defamation Claims "
        "to Proceed: https://www.newsmax.com/newsfront/trump-nytimes-defamation/2026/11/19/id/1276942/"
    )
    ACCOMPLISHMENTS = (
        "Trump Hits 17 Major Accomplishments in 2026: "
        "https://www.newsmax.com/newsfront/donald-trump-congress-economy/2026/12/25/id/1280734/"
    )
    PRESSER = "Press Conference at Mar-a-Lago, on CUBA, at 9:30! Thank you! President DJT"

    def test_cuba_attack_post_passes(self):
        self.assertEqual(live.trump_tag(self.CUBA), "important")
        summary = live.plain_summary(self.CUBA)
        self.assertIn("Cuba", summary)
        self.assertNotEqual(summary, "Trump says US attacked Cuba")
        self.assertEqual(live.summary_quality_problems(summary, self.CUBA), [])
        statement = (
            "A STATEMENT FROM THE PRESIDENT OF THE UNITED STATES At my direction, the United States "
            "Military and the United States Southern Command have launched a precision strike against Cuba. "
            "View image"
        )
        self.assertEqual(live.trump_tag(statement), "important")

    def test_newsmax_legal_and_accomplishments_are_dropped(self):
        self.assertIsNone(live.trump_tag(self.LEGAL))
        self.assertIsNone(live.trump_tag(self.ACCOMPLISHMENTS))

    def test_empty_press_conference_announcement_is_dropped(self):
        self.assertIsNone(live.trump_tag(self.PRESSER))

    def test_export_controls_post_is_important(self):
        text = (
            "I am not going to sign the Export Controls Modernization Act of 2026 because it is "
            "not necessary, and does serious damage to our relationship with China."
        )
        self.assertIn(live.trump_tag(text), ("important", "bearish", "bullish"))
        summary = live.plain_summary(text)
        self.assertIn("Export Controls", summary)
        self.assertNotEqual(summary, "US chip export fight with China")
        self.assertEqual(live.summary_quality_problems(summary, text), [])

    def test_duplicate_cuba_truth_social_posts_are_deduped(self):
        popular = (
            "The attack on Cuba was very popular within the United States, especially among the "
            "Hispanic Community. Emmanuel Macron, soon to be the former President of France, which "
            "has absolutely nothing to do with Cuba, and never will, was against the strike."
        )
        statement = (
            "A STATEMENT FROM THE PRESIDENT OF THE UNITED STATES At my direction, the United States "
            "Military and the United States Southern Command have launched a precision strike against Cuba."
        )
        posts = [
            {
                "text": popular,
                "summary": live.plain_summary(popular),
                "source": "Truth Social",
                "ts": 1798482225.0,
                "tag": live.trump_tag(popular),
            },
            {
                "text": statement,
                "summary": live.plain_summary(statement),
                "source": "Truth Social",
                "ts": 1798441683.0,
                "tag": live.trump_tag(statement),
            },
        ]
        self.assertIn("Cuba", posts[0]["summary"])
        self.assertTrue("Cuba" in posts[1]["summary"] or "strike" in posts[1]["summary"].lower())
        self.assertNotEqual(posts[0]["summary"], "Trump says US attacked Cuba")
        self.assertNotEqual(posts[1]["summary"], "Trump says US attacked Cuba")
        self.assertEqual(posts[0]["tag"], "important")
        self.assertEqual(posts[1]["tag"], "important")
        out = live.dedupe_items(posts, "text", 5)
        self.assertGreaterEqual(len(out), 1)
        self.assertEqual(out[0]["text"], popular)
        self.assertEqual(out[0]["tag"], "important")


if __name__ == "__main__":
    unittest.main()
