"""Regression tests for Daily bias headline and Trump-post quality."""
import os
import sys
import unittest
from xml.etree.ElementTree import Element, SubElement

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))

import live  # noqa: E402

AA_CUBA = "American Airlines pauses Cuba flights until at least Jan. 2, following post-attack ban by FAA"
MEGASPEED = "How Megaspeed Became a Conduit for Nvidia Chips to China"
HORMUZ = "Trump says U.S. has 'total control' of Hormuz as Iran questions Washington's commitment to talks"
OIL = "Oil prices rise as Hormuz tanker attacks revive supply concerns"
BBC_ANALYSTS = "Trump said Cuba's drones and weapons were a threat - what do analysts believe?"
BBC_LINK = "https://www.bbc.co.uk/news/articles/c6d99q3lgje4o?at_medium=RSS&at_campaign=rss"
GV_WIRE = "Ex-Trump Adviser's Firm Seeks Control of Canadian Mining Co. With Stake in Cuba's Cobalt Industry"
SAUDI = "Saudi Prince Alwaleed's Firm Sells $2 Billion of Global Stocks"
INTEREST = (
    "Interest Expense is our Number One cost, higher than the Military, or anything else! "
    "With Switzerland at ZERO, only because we buy so much from them, and other countries near ZERO, "
    "the United States has to seriously look at its going forward Cost Structure. We should pay the "
    "lowest Interest Rates in the World because almost all of these countries that are paying a lower "
    "Interest Rate than us, are being substantially subsidized by the United States, and they are far "
    "less credit worthy. The Federal Reserve, not China, Russia, or anyone else, is our Country's "
    "biggest and most dangerous enemy."
)
EXPORT = (
    "I am not going to sign the Export Controls Modernization Act of 2026 because it is "
    "not necessary, and does serious damage to our relationship with China."
)
IRAN = 'Iran says that their Nuclear Activity is "stronger than before." What is that all about? President DJT'
SOMALI = (
    "Biden and the Democrats imported hundreds of thousands of Somali SCAMMERS into our Country who have "
    "looted BILLIONS in Welfare Dollars from the American People, and who are sending this money back to "
    "Somalia where it routinely winds up in the hands of criminals, terrorists, and radical jihadists. "
    "To stop these scammers, and protect American National Security, I am directing my Administration to "
    "institute a BAN on these money transfers from the United States to Somalia known as remittances. "
    "This will soon be fully-implemented via an upcoming Executive Order."
)


class TestObservedNewsBugs(unittest.TestCase):
    def _assert_faithful(self, source, banned=()):
        summary = live.make_summary(source)
        self.assertTrue(summary)
        self.assertFalse(summary.endswith("…") or summary.endswith("..."))
        self.assertNotIn("…", summary)
        self.assertEqual(live.summary_quality_problems(summary, source), [], summary)
        for bad in banned:
            self.assertNotEqual(summary, bad)
            self.assertNotIn(bad, summary)
        return summary

    def test_american_airlines_cuba_flights_are_not_summarized_as_us_attack(self):
        summary = self._assert_faithful(AA_CUBA, ("US attacked Cuba", "Trump says US attacked Cuba"))
        self.assertIn("American Airlines", summary)
        self.assertIn("Cuba", summary)
        self.assertTrue(live.us_market_story(AA_CUBA, "CNBC"))

    def test_megaspeed_nvidia_story_is_not_a_vague_chip_fight(self):
        summary = self._assert_faithful(MEGASPEED, ("US chip export fight with China",))
        self.assertIn("Megaspeed", summary)
        self.assertIn("Nvidia", summary)

    def test_interest_expense_post_is_not_trump_attacked_the_fed(self):
        summary = self._assert_faithful(INTEREST, ("Trump attacked the Fed",))
        self.assertIn("Interest Expense", summary)
        self.assertIn(live.trump_tag(INTEREST), ("important", "bearish", "bullish"))

    def test_export_controls_post_keeps_the_refusal_to_sign(self):
        summary = self._assert_faithful(EXPORT, ("US chip export fight with China",))
        self.assertIn("Export Controls", summary)
        self.assertIn(live.trump_tag(EXPORT), ("important", "bearish", "bullish"))

    def test_iran_nuclear_post_is_not_vague_military_news(self):
        summary = self._assert_faithful(IRAN, ("Iran military news in focus",))
        self.assertIn("Nuclear", summary)
        self.assertEqual(live.trump_tag(IRAN), "important")

    def test_long_hormuz_headline_is_short_and_complete(self):
        summary = self._assert_faithful(HORMUZ)
        self.assertLessEqual(len(summary), live.SUMMARY_LIMIT)
        self.assertIn("Hormuz", summary)
        self.assertFalse(summary.endswith("Washington's"))

    def test_bbc_analyst_headline_keeps_bbc_as_source(self):
        item = Element("item")
        SubElement(item, "title").text = BBC_ANALYSTS
        SubElement(item, "link").text = BBC_LINK
        title, source, link = live.parse_feed_item(item, "BBC")
        self.assertEqual(source, "BBC")
        self.assertIn("what do analysts believe?", title)
        self.assertTrue(live.us_market_story(title, source, link))
        repaired_title, repaired_source = live.repair_cached_source(
            "Trump said Cuba's drones and weapons were a threat",
            "what do analysts believe?",
            BBC_LINK,
        )
        self.assertEqual(repaired_source, "BBC")
        self.assertFalse(live.sane_source("what do analysts believe?"))
        summary = live.make_summary(title)
        self.assertEqual(live.summary_quality_problems(summary, title, source), [])

    def test_low_relevance_mining_and_saudi_sale_are_dropped(self):
        self.assertFalse(live.us_market_story(GV_WIRE, "GV Wire"))
        self.assertFalse(live.us_market_story(SAUDI, "Bloomberg", "https://www.bloomberg.com"))
        self.assertFalse(live.reliable_source("GV Wire"))

    def test_somali_welfare_post_is_hidden(self):
        self.assertIsNone(live.trump_tag(SOMALI))

    def test_rising_oil_is_bearish_for_mnq(self):
        self.assertEqual(live.sentiment(OIL), "bearish")
        summary = self._assert_faithful(OIL)
        self.assertIn("Oil", summary)

    def test_short_reliable_tokens_do_not_substring_match(self):
        false_friends = [
            ("Capital Wire", ""),
            ("Apple Insider", ""),
            ("The Paper", ""),
            ("After Hours", ""),
            ("Left Coast News", "https://leftcoast.example/cuba-story"),
            ("GV Wire", "https://news.google.com/rss/articles/after-capital-apple-paper-shift"),
            ("Unknown Blog", "https://news.google.com/rss/articles/CBMiapftxxxx"),
        ]
        for source, link in false_friends:
            self.assertFalse(live.reliable_source(source, link), source)
            self.assertFalse(
                live.us_market_story(
                    "Trump says Cuba posed a direct threat after U.S. attacks island",
                    source,
                    link,
                ),
                source,
            )
        self.assertTrue(live.reliable_source("AP"))
        self.assertTrue(live.reliable_source("AP News"))
        self.assertTrue(live.reliable_source("Associated Press"))
        self.assertTrue(live.reliable_source("FT"))
        self.assertTrue(live.reliable_source("Financial Times"))
        self.assertTrue(live.reliable_source("Unknown", "https://apnews.com/article/cuba-strike"))
        self.assertTrue(live.reliable_source("Unknown", "https://www.ft.com/content/cuba-strike"))
        self.assertEqual(live.source_from_link("https://apnews.com/article/cuba-strike"), "Associated Press")
        self.assertEqual(live.source_from_link("https://www.ft.com/content/cuba-strike"), "Financial Times")
        self.assertEqual(live.source_from_link("https://news.google.com/rss/articles/CBMiapftxxxx"), "")

    def test_google_source_tag_beats_title_split(self):
        item = Element("item")
        SubElement(item, "title").text = "Stocks rise as markets shrug off US attack on Cuba - Reuters"
        source = SubElement(item, "source")
        source.text = "Reuters"
        source.set("url", "https://www.reuters.com")
        SubElement(item, "link").text = "https://news.google.com/rss/articles/example"
        title, src, _link = live.parse_feed_item(item, "Google News")
        self.assertEqual(src, "Reuters")
        self.assertEqual(title, "Stocks rise as markets shrug off US attack on Cuba")


class TestQualitySafeguards(unittest.TestCase):
    def test_invented_summary_is_rejected(self):
        problems = live.summary_quality_problems("US attacked Cuba", AA_CUBA, "CNBC")
        self.assertTrue(problems)
        problems = live.summary_quality_problems("Trump attacked the Fed", INTEREST[:180], "Truth Social")
        self.assertTrue(any("invented" in p or "Fed" in p or "attack" in p for p in problems))

    def test_ellipsis_and_bad_source_are_flagged(self):
        problems = live.summary_quality_problems(
            "Trump says U.S. has 'total control' of Hormuz as Iran questions Washington's…",
            HORMUZ,
            "what do analysts believe?",
        )
        self.assertTrue(any("ellipsis" in p for p in problems))
        self.assertTrue(any("source" in p for p in problems))

    def test_cached_items_are_resummarized(self):
        stale = {
            "title": AA_CUBA,
            "summary": "US attacked Cuba",
            "source": "CNBC",
            "link": "https://www.cnbc.com/2026/12/28/cuba-flights-halted-after-us-attack.html",
            "sentiment": "bearish",
        }
        polished = live.polish_headline(stale)
        self.assertNotEqual(polished["summary"], "US attacked Cuba")
        self.assertEqual(live.summary_quality_problems(polished["summary"], AA_CUBA, polished["source"]), [])

        stale_post = {
            "text": INTEREST[:280],
            "full_text": INTEREST,
            "summary": "Trump attacked the Fed",
            "source": "Truth Social",
            "tag": "important",
        }
        polished_post = live.polish_trump(stale_post)
        self.assertNotEqual(polished_post["summary"], "Trump attacked the Fed")
        self.assertEqual(
            live.summary_quality_problems(polished_post["summary"], INTEREST, "Truth Social"),
            [],
        )

    def test_quality_helpers_do_not_raise_on_junk(self):
        self.assertEqual(live.make_summary(""), "")
        self.assertIsInstance(live.summary_quality_problems(None, None, None), list)
        self.assertEqual(live.polish_headline({})["summary"], "")
        self.assertEqual(live.polish_trump({})["source"], "Truth Social")


if __name__ == "__main__":
    unittest.main()
