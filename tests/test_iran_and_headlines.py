"""Jan 1 Iran Truth Social posts and short Daily bias headlines."""
import os
import sys
import unittest
from email.utils import parsedate_to_datetime

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))

import health  # noqa: E402
import live  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures")
STRIKE_HTML = open(os.path.join(FIXTURES, "iran_strike_2027_01_01.html"), encoding="utf-8").read()
CONF_HTML = open(os.path.join(FIXTURES, "iran_news_conference_2027_01_02.html"), encoding="utf-8").read()
FEED_XML = open(os.path.join(FIXTURES, "trump_iran_jan1.xml"), "rb").read()

OIL_IRAN = "Oil jumps in offshore trading, bitcoin slides as U.S. and Israel launch new strikes on Iran"
STOCK_CLOSE = "Dow, S&P 500 and Nasdaq close lower, as stocks end turbulent 2026 on a down note"
BURNHAM = "Burnham urged alternative to Iran strikes in Trump call, No 10 says"
NVDA_VALUE = "Nvidia Is at 9.3 Times Forward Earnings, and Wall Street Is Losing Interest"


def _post(html):
    return live.strip_trump_media(live.clean(html))


def _assert_short_complete(test, summary, source):
    test.assertTrue(summary)
    test.assertNotIn("…", summary)
    test.assertFalse(summary.endswith("..."))
    test.assertLessEqual(len(summary), live.SUMMARY_LIMIT)
    cleaned = summary.replace("A.M.", "AM").replace("P.M.", "PM").replace("U.S.", "US")
    test.assertEqual(cleaned.count(". "), 0)
    test.assertEqual(live.summary_quality_problems(summary, source, "Truth Social"), [], summary)
    test.assertFalse(live.summary_too_long(summary), summary)
    test.assertFalse(live.summary_incomplete(summary, source), summary)


class TestIranTruthSocialPosts(unittest.TestCase):
    def test_html_clean_does_not_glue_the_statement_header(self):
        text = _post(STRIKE_HTML)
        self.assertNotIn("AMERICAThis", text)
        self.assertIn("This evening, the United States struck", text)
        self.assertTrue(text.startswith("A STATEMENT FROM DONALD J. TRUMP"))

    def test_iran_strike_post_is_one_short_line_and_not_bullish(self):
        text = _post(STRIKE_HTML)
        summary = live.make_summary(text)
        _assert_short_complete(self, summary, text)
        self.assertIn("Iran", summary)
        self.assertTrue("struck" in summary.lower() or "missile" in summary.lower())
        self.assertNotEqual(live.trump_tag(text), "bullish")
        self.assertEqual(live.trump_tag(text), "bearish")
        self.assertNotEqual(live.sentiment(text), "bullish")

    def test_iran_news_conference_post_is_one_short_line(self):
        text = _post(CONF_HTML)
        summary = live.make_summary(text)
        _assert_short_complete(self, summary, text)
        self.assertIn("Iran", summary)
        self.assertTrue("conference" in summary.lower() or "9" in summary)
        self.assertIn(live.trump_tag(text), ("bearish", "important"))
        self.assertNotEqual(live.trump_tag(text), "bullish")

    def test_fetch_trump_keeps_both_iran_posts(self):
        now_ts = parsedate_to_datetime("Sat, 02 Jan 2027 02:00:00 +0000").timestamp()
        old_get = live.get
        try:
            live.get = lambda url, timeout=20: FEED_XML
            ok, posts = live.fetch_trump(now_ts)
        finally:
            live.get = old_get
        self.assertTrue(ok)
        summaries = [p.get("summary") or "" for p in posts]
        blob = " | ".join(summaries)
        self.assertTrue(any("Iran" in s and ("struck" in s.lower() or "missile" in s.lower()) for s in summaries), blob)
        self.assertTrue(any("Iran" in s and "conference" in s.lower() for s in summaries), blob)
        for post in posts:
            source = post.get("full_text") or post.get("text") or ""
            _assert_short_complete(self, post.get("summary"), source)
            self.assertNotEqual(post.get("tag"), "bullish")
            if "struck the Islamic Republic of Iran" in source:
                self.assertEqual(post.get("tag"), "bearish")

    def test_fallback_keeps_an_important_post_when_the_normal_summarizer_fails(self):
        text = _post(STRIKE_HTML)
        old_plain = live.plain_summary
        try:
            live.plain_summary = lambda _text: ""
            summary = live.make_summary(text)
        finally:
            live.plain_summary = old_plain
        _assert_short_complete(self, summary, text)
        self.assertIn("Iran", summary)

    def test_war_strike_missile_language_is_not_tagged_bullish(self):
        samples = [
            "The United States launched missile strikes against Iran.",
            "US bombers attacked Iran overnight.",
            "Airstrikes and drone bombs hit Iran.",
        ]
        for text in samples:
            self.assertNotEqual(live.sentiment(text), "bullish", text)
            self.assertEqual(live.trump_tag(text), "bearish", text)


class TestShortHeadlines(unittest.TestCase):
    def test_live_iran_and_close_headlines_become_short_plain_lines(self):
        cases = [
            (OIL_IRAN, "Oil jumps, bitcoin falls as US and Israel hit Iran."),
            ("Trump says the U.S. has launched airstrikes against Iran", "Trump: US launched airstrikes on Iran."),
            (BURNHAM, "Burnham urged alternative to Iran strikes."),
            ("UK withdraws embassy staff from Iran as Trump weighs major military strikes", "UK pulls embassy staff from Iran."),
            ("Cuba says drones targeted in US strikes were for 'defensive' use", "Cuba says drones hit by US were defensive."),
            ("China Sets Framework for Retaliation Against Financial Sanctions", "China sets rules to hit back at sanctions."),
            ("Jump in Oil Prices Serves as Reminder of Iran War's Economic Toll", "Oil jumps on Iran war toll."),
            (STOCK_CLOSE, "Stocks end 2026 lower."),
            ("Oil prices post biggest annual gain in 5 years as Trump weighs renewed Iran strikes", "Oil prices up most in 5 years on Iran strikes."),
            ("Stocks down sharply in final hour of 2026 as inflation fears push up bond yields", "Stocks fall hard in last hour of 2026."),
            ("Copper prices jump the most since July 2025 after Trump's 15% tariff", "Copper jumps after Trump's 15% tariff."),
            ("Traders expect three Fed rate hikes by June as inflation risks rise", "Traders expect 3 Fed rate hikes by June."),
        ]
        for title, expected in cases:
            summary = live.make_summary(title)
            self.assertEqual(summary, expected, title)
            self.assertLessEqual(live._headline_word_count(summary), 10, summary)
            self.assertNotIn("…", summary)
            self.assertFalse(summary.endswith("..."))
            self.assertEqual(live.summary_quality_problems(summary, title, "CNBC"), [], summary)
            self.assertNotIn("retaliation", summary.lower())
            polished = live.polish_headline({
                "title": title,
                "summary": title,
                "source": "CNBC",
                "link": "https://www.cnbc.com/story",
            })
            self.assertEqual(polished["summary"], expected, title)

    def test_nvidia_valuation_opinion_is_dropped(self):
        self.assertTrue(live.low_value_headline(NVDA_VALUE))
        self.assertFalse(live.us_market_story(NVDA_VALUE, "CNBC"))
        self.assertFalse(live.us_market_story(NVDA_VALUE, "MarketWatch"))

    def test_health_flags_dropped_important_news(self):
        now = health.parse_et("2027-01-02 02:00")
        live_data = {
            "updated_et": "2027-01-02 01:55",
            "ok": {"headlines": True, "feeds": {"CNBC": True}},
            "dropped_important": 2,
        }
        problems = health.check_news(now, live=live_data, max_age_min=20)
        self.assertTrue(any("important news dropped" in p for p in problems))
        live_data["dropped_important"] = 0
        self.assertEqual(health.check_news(now, live=live_data, max_age_min=20), [])


if __name__ == "__main__":
    unittest.main()


class DenialAndRelief(unittest.TestCase):
    def test_denial_and_no_more_attacks_not_bearish(self):
        from engine import live
        for text in ("Iran denies it fired missiles at US base",
                     "Iran has agreed to talks and there will be no more attacks."):
            self.assertNotEqual(live.sentiment(text), "bearish", text)

    def test_real_strike_still_bearish(self):
        from engine import live
        self.assertEqual(live.sentiment("US strikes Iran nuclear sites, oil jumps"), "bearish")
