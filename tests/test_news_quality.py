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
        self.assertTrue(live.explainer_headline(title))
        self.assertFalse(live.us_market_story(title, source, link))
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


CUBA_RIVALRY = "How the rivalry between the US and Cuba began"
TECH_LOWS = "Tech stocks hit day's lows as Congress seeks testimony from AI leaders"
WHY_CUBA = "Why has the US struck Cuba and what do we know so far?"
PUTIN_PRISONERS = (
    "I just spoke to President Vladimir Putin concerning the War with Russia and Ukraine. "
    "He has just released 1,000 prisoners, and will additionally be doing a prisoner swap of "
    "1,404 prisoners, 702 on each side. I am happy to report that this will all be done, prior "
    "to the New Year, so that everyone, who has suffered so much, can be home with their families. "
    "It will take place tomorrow. President DONALD J. TRUMP"
)
POW_EXCHANGE = (
    "The final 1,400 Prisoners of War covered by the Agreement my Team negotiated in Abu Dhabi "
    "between Russia and Ukraine (700 from each side) will be exchanged and released in Belarus on "
    "December 30th and 31st, and are expected to be HOME in time for the New Year. This will complete "
    "the LARGEST Prisoner Exchange of this terrible War."
)
DOW_MINUTES = (
    "Stock Market Today: Dow drops 400 points, S&P 500 and Nasdaq also fall with investors on edge "
    "ahead of the release of Fed minutes — live updates"
)
FED_CALENDAR = "Economic calendar: We'll learn at 2 p.m. what's been on Fed minds"


class TestDec29NewsQuality(unittest.TestCase):
    def test_cuba_rivalry_explainer_is_dropped_and_not_rewritten_as_fact(self):
        self.assertTrue(live.explainer_headline(CUBA_RIVALRY))
        self.assertFalse(live.us_market_story(CUBA_RIVALRY, "BBC"))
        summary = live.make_summary(CUBA_RIVALRY)
        self.assertNotEqual(summary, "The rivalry between the US and Cuba began")
        self.assertTrue(summary.lower().startswith("how "))
        self.assertEqual(live.summary_quality_problems(summary, CUBA_RIVALRY, "BBC"), [])

    def test_why_and_what_we_know_explainers_are_dropped(self):
        self.assertFalse(live.us_market_story(WHY_CUBA, "BBC"))
        self.assertFalse(live.us_market_story("How Trump is wielding Venezuela's oil to push for regime change in Cuba", "CNBC"))
        self.assertTrue(live.us_market_story(
            "American Airlines pauses Cuba flights until at least Jan. 2, following post-attack ban by FAA",
            "CNBC",
        ))

    def test_prisoner_exchange_posts_keep_the_release(self):
        putin = live.make_summary(PUTIN_PRISONERS)
        self.assertIn("prisoner", putin.lower())
        self.assertTrue("released" in putin.lower() or "swap" in putin.lower())
        self.assertNotEqual(putin, "I just spoke to President Vladimir Putin concerning the War with Russia and Ukraine.")
        self.assertEqual(live.summary_quality_problems(putin, PUTIN_PRISONERS, "Truth Social"), [])

        pow_line = live.make_summary(POW_EXCHANGE)
        self.assertIn("released", pow_line.lower())
        self.assertNotEqual(
            pow_line,
            "The final 1,400 Prisoners of War covered by the Agreement my Team negotiated in Abu Dhabi between Russia and Ukraine",
        )
        self.assertEqual(live.summary_quality_problems(pow_line, POW_EXCHANGE, "Truth Social"), [])

    def test_live_updates_and_pm_headlines_stay_complete(self):
        dow = live.make_summary(DOW_MINUTES)
        self.assertFalse(dow.endswith("—") or dow.endswith("-") or dow.endswith("minutes —"))
        self.assertIn("Fed minutes", dow)
        self.assertEqual(live.summary_quality_problems(dow, DOW_MINUTES, "MarketWatch"), [])

        cal = live.make_summary(FED_CALENDAR)
        self.assertIn("Fed minds", cal)
        self.assertNotEqual(cal, "Economic calendar: We'll learn at 2 p.m.")
        self.assertEqual(live.summary_quality_problems(cal, FED_CALENDAR, "MarketWatch"), [])

    def test_tech_stocks_day_lows_are_bearish(self):
        self.assertEqual(live.sentiment(TECH_LOWS), "bearish")
        self.assertEqual(
            live.sentiment("Dow, S&P 500 and Nasdaq down sharply as Fed releases December meeting minutes"),
            "bearish",
        )
        self.assertEqual(
            live.sentiment("Treasury yields edge higher ahead of Fed minutes, as traders weigh a January hike"),
            "bearish",
        )
        self.assertEqual(live.sentiment("S&P and Nasdaq open higher as chip and cybersecurity stocks rally"), "bullish")

    def test_cached_cutoff_items_are_repaired_on_refresh(self):
        stale = {
            "title": CUBA_RIVALRY,
            "summary": "The rivalry between the US and Cuba began",
            "source": "BBC",
            "link": "https://www.bbc.co.uk/news/articles/cuba-rivalry",
            "sentiment": "neutral",
        }
        polished = live.polish_headline(stale)
        self.assertNotEqual(polished["summary"], "The rivalry between the US and Cuba began")
        self.assertFalse(live.us_market_story(polished["title"], polished["source"], polished["link"]))

        stale_post = {
            "text": POW_EXCHANGE[:280],
            "full_text": POW_EXCHANGE,
            "summary": "The final 1,400 Prisoners of War covered by the Agreement my Team negotiated in Abu Dhabi between Russia and Ukraine",
            "source": "Truth Social",
            "tag": "bullish",
        }
        polished_post = live.polish_trump(stale_post)
        self.assertIn("released", polished_post["summary"].lower())
        self.assertEqual(
            live.summary_quality_problems(polished_post["summary"], POW_EXCHANGE, "Truth Social"),
            [],
        )

    def test_company_news_keeps_reuters_and_drops_opinion_and_reddit(self):
        import companies
        items = [
            {"title": "Is Reddit Stock's Next Big Thing Already Here?", "publisher": "Trefis", "link": "https://www.trefis.com/meta"},
            {"title": "Nvidia Just Hit a Reality Check", "publisher": "24/7 Wall St.", "link": "https://247wallst.com/nvidia"},
            {"title": "Why Does Nightview Capital Believe Microsoft's AI Advantage Is Difficult to Replicate?", "publisher": "Insider Monkey", "link": "https://www.insidermonkey.com/msft"},
            {"title": "A Reddit thread about Meta ads", "publisher": "Reddit", "link": "https://www.reddit.com/r/stocks/comments/meta"},
            {"title": "Nvidia's grip on AI market loosens as Huang's troubles persist", "publisher": "Reuters", "link": "https://www.reuters.com/technology/nvidia"},
            {"title": "Meta Platforms faces advertiser questions from Wall Street", "publisher": "CNBC", "link": "https://www.cnbc.com/meta"},
            {"title": "Apple and Amazon Went From Worst to First", "publisher": "Motley Fool", "link": "https://www.fool.com/apple"},
            {"title": "Capital Wire says Apple suppliers cut output", "publisher": "Capital Wire", "link": "https://capitalwire.example/apple"},
        ]
        nvda = companies.news_for(None, ticker="NVDA", name="NVIDIA", items=items, n=3)
        self.assertEqual([n["source"] for n in nvda], ["Reuters"])
        meta = companies.news_for(None, ticker="META", name="Meta Platforms", items=items, n=3)
        self.assertEqual([n["source"] for n in meta], ["CNBC"])
        self.assertFalse(any("Reddit" in (n["title"] + n["source"]) for n in meta))
        aapl = companies.news_for(None, ticker="AAPL", name="Apple", items=items, n=3)
        self.assertEqual(aapl, [])
        self.assertFalse(live.reliable_source("Capital Wire"))
        self.assertFalse(companies.reliable_company_news("Apple suppliers cut output", "Capital Wire", "https://capitalwire.example/apple"))
        self.assertTrue(companies.reliable_company_news("Nvidia earnings beat estimates", "Reuters", "https://www.reuters.com/nvidia"))
        self.assertTrue(companies.reliable_company_news("Unknown", "AP", "https://apnews.com/article/nvidia"))

    def test_company_news_filter_degrades_instead_of_raising(self):
        import companies
        self.assertEqual(companies.news_for(None, ticker="NVDA", name="NVIDIA", items=[{"bad": True}], n=2), [])
        self.assertFalse(companies.reliable_company_news(None, None, None))
        self.assertEqual(companies.news_for(None, ticker="", name="", items=None, n=2), [])


WAR_PORN_DENIAL = (
    "The story about me receiving “graphic war pornography” of people and soldiers being vaporized, "
    "as though I enjoy it, is FAKE NEWS! Not only don’t I receive it, if I did, I would be repulsed. "
    "These are all made up stories by people that want to remain relevant, but have lost such "
    "credibility that they can’t. It’s important for me to respond to these things, even though there "
    "should be no reason to do so. In referring to Iran, we’ve lost 18 people over a very long period "
    "of time, as opposed to hundreds of thousands of people being lost in other Wars, and I’ve won the "
    "Wars in both Venezuela and Iran. See chart attached. Don’t believe these people that have lost "
    "their prestige and relevance. They are a waste of time, and grasping at straws. These are made up "
    "stories, FICTION, and that’s not what MAGA is all about! President DONALD J. TRUMP"
)
PUTIN_LIVE = (
    "I just spoke to President Vladimir Putin concerning the War with Russia and Ukraine. He has just "
    "released 1,000 prisoners, and will additionally be doing a prisoner swap of 1,404 prisoners, 702 "
    "on each side. I am happy to report that this will all be done, prior to the New Year, so that "
    "everyone, who has suffered so much, can be home with their families. It will take place tomorrow. "
    "I get the strong feeling that President Putin would like to end the War, and see PEACE! Likewise, "
    "the European Leaders would like to see Peace — That is a powerful combination! Thank you for your "
    "attention to this matter. President DONALD J. TRUMP"
)
CUT_DENIAL = 'The story about me receiving "graphic war pornography" of people and soldiers being vaporized'
LONG_PUTIN = (
    "I just spoke to President Vladimir Putin concerning the War with Russia and Ukraine. "
    "He has just released 1,000 prisoners, and will additionally be doing a prisoner swap of "
    "1,404 prisoners, 702 on each side."
)
TARIFF_DENIAL = (
    "The story about me raising tariffs on China is FAKE NEWS! I will not raise those tariffs."
)
NOT_ATTACK = "The United States did not attack Cuba."


class TestDec31SummaryBugs(unittest.TestCase):
    def test_war_porn_denial_is_hidden_as_a_neutral_personal_post(self):
        self.assertEqual(live.sentiment(WAR_PORN_DENIAL), "neutral")
        self.assertTrue(live.trump_personal_media(WAR_PORN_DENIAL))
        self.assertIsNone(live.trump_tag(WAR_PORN_DENIAL))
        self.assertEqual(live.trump_tag(IRAN), "important")
        self.assertEqual(live.trump_tag(TARIFF_DENIAL), "bearish")

    def test_denial_summary_keeps_fake_news_and_does_not_cut_at_as_though(self):
        summary = live.make_summary(WAR_PORN_DENIAL)
        self.assertIn("FAKE NEWS", summary.upper())
        self.assertNotEqual(summary, CUT_DENIAL)
        self.assertFalse(summary.endswith("vaporized"))
        self.assertNotIn("as though", summary.lower())
        self.assertLessEqual(len(summary), live.SUMMARY_LIMIT)
        self.assertEqual(live.summary_quality_problems(summary, WAR_PORN_DENIAL, "Truth Social"), [])
        self.assertTrue(live.summary_quality_problems(CUT_DENIAL, WAR_PORN_DENIAL, "Truth Social"))

    def test_putin_prisoner_summary_is_short_plain_and_keeps_the_swap(self):
        summary = live.make_summary(PUTIN_LIVE)
        self.assertLessEqual(len(summary), live.SUMMARY_LIMIT)
        self.assertNotEqual(summary, LONG_PUTIN)
        self.assertFalse(summary.lower().startswith("i just spoke"))
        self.assertIn("prisoner", summary.lower())
        self.assertTrue("released" in summary.lower() or "swap" in summary.lower())
        self.assertIn("1,000", summary)
        self.assertIn("1,404", summary)
        self.assertEqual(summary.count(". "), 0)
        self.assertEqual(live.summary_quality_problems(summary, PUTIN_LIVE, "Truth Social"), [])
        self.assertTrue(live.summary_quality_problems(LONG_PUTIN, PUTIN_LIVE, "Truth Social"))
        self.assertEqual(live.trump_tag(PUTIN_LIVE), "bullish")

    def test_negation_and_as_though_safeguards_reject_flipped_summaries(self):
        self.assertTrue(live.summary_drops_negation("The United States did attack Cuba.", NOT_ATTACK))
        self.assertTrue(live.summary_quality_problems("The United States did attack Cuba.", NOT_ATTACK))
        kept = live.make_summary(NOT_ATTACK)
        self.assertIn("not", kept.lower())
        self.assertEqual(live.summary_quality_problems(kept, NOT_ATTACK), [])
        as_if = "Stocks fell, as if the Fed had already hiked, after the jobs report."
        self.assertIn("as if", live.make_summary(as_if).lower())
        export = live.make_summary(EXPORT)
        self.assertIn("not", export.lower())
        self.assertIn("Export Controls", export)

    def test_cached_and_ai_like_summaries_are_rejected_or_refreshed(self):
        stale_denial = {
            "text": WAR_PORN_DENIAL[:280],
            "full_text": WAR_PORN_DENIAL,
            "summary": CUT_DENIAL,
            "source": "Truth Social",
            "tag": "important",
            "sentiment": "neutral",
        }
        polished = live.polish_trump(stale_denial)
        self.assertNotEqual(polished["summary"], CUT_DENIAL)
        self.assertIn("FAKE NEWS", polished["summary"].upper())
        self.assertIsNone(live.trump_tag(polished["full_text"]))
        self.assertNotIn("tag", polished)

        stale_putin = {
            "text": PUTIN_LIVE[:280],
            "full_text": PUTIN_LIVE,
            "summary": LONG_PUTIN,
            "source": "Truth Social",
            "tag": "bullish",
        }
        polished_putin = live.polish_trump(stale_putin)
        self.assertNotEqual(polished_putin["summary"], LONG_PUTIN)
        self.assertLessEqual(len(polished_putin["summary"]), live.SUMMARY_LIMIT)
        self.assertEqual(
            live.summary_quality_problems(polished_putin["summary"], PUTIN_LIVE, "Truth Social"),
            [],
        )

        ai_cut = CUT_DENIAL
        ai_long = LONG_PUTIN
        ai_flip = "Trump received graphic war pornography"
        self.assertTrue(live.summary_quality_problems(ai_cut, WAR_PORN_DENIAL, "Truth Social"))
        self.assertTrue(live.summary_quality_problems(ai_long, PUTIN_LIVE, "Truth Social"))
        self.assertTrue(live.summary_quality_problems(ai_flip, WAR_PORN_DENIAL, "Truth Social"))
        self.assertGreaterEqual(live.SUMMARY_V, 4)


CUBA_ORDER = (
    "Today I proudly signed an Order implementing the Communist Control Act, Bipartisan Legislation "
    "enacted under President Eisenhower, to prevent extremist or seditious organizations operating "
    "inside the United States, including those of foreign origin, from illegally conspiring with the "
    "Communist Regime in Cuba or, from illegally seeking to overthrow the U.S. system of Government "
    "with Communism. President DONALD J. TRUMP"
)
CUBA_ORDER_DUMP = (
    "Today I proudly signed an Order implementing the Communist Control Act, Bipartisan Legislation "
    "enacted under President Eisenhower, to prevent extremist or seditious organizations operating "
    "inside the United States, including those of foreign origin, from illegally conspiring with the "
    "Communist Regime in Cuba or, from illegally seeking to overthrow the U.S. system of Government "
    "with Communism."
)
NVDA_PREDICTION = "Prediction: Nvidia Stock Will Trade at This Price by the End of 2027"
SERVICENOW_LIST = "ServiceNow stands out on this list of stocks expected to recover in 2027"
IRAN_OUTLOOK = "Will the Iran war end in 2027? Why experts see a prolonged standoff"
WALL_STREET_OUTLOOK = "Wall Street's 2027 Risks to Watch Span AI Chaos to Debt Crisis"
STOCK_CLOSE = "Dow, S&P 500 and Nasdaq close lower, as stocks end turbulent 2026 on a down note"
IRAN_DENIAL = "'Nothing imminent' planned against Iran, Trump says after reports he was weighing strikes"


class TestJan1ShortHardNews(unittest.TestCase):
    def test_communist_control_post_is_one_short_complete_line(self):
        summary = live.make_summary(CUBA_ORDER)
        self.assertLess(len(summary), len(CUBA_ORDER_DUMP) // 2)
        self.assertLessEqual(len(summary.split()), 28)
        self.assertNotEqual(summary, CUBA_ORDER_DUMP)
        self.assertNotIn("Today I proudly", summary)
        self.assertIn("Cuba", summary)
        self.assertIn("illegally", summary.lower())
        self.assertTrue("signed" in summary.lower() or "Order" in summary)
        self.assertIn("Communist Control Act", summary)
        self.assertFalse(summary.endswith("with") or summary.endswith("from"))
        self.assertEqual(live.summary_quality_problems(summary, CUBA_ORDER, "Truth Social"), [])
        self.assertTrue(live.summary_too_long(CUBA_ORDER_DUMP))
        self.assertTrue(live.summary_quality_problems(CUBA_ORDER_DUMP, CUBA_ORDER, "Truth Social"))
        self.assertEqual(live.trump_tag(CUBA_ORDER), "important")

    def test_prediction_listicle_and_outlook_headlines_are_dropped(self):
        junk = [
            (NVDA_PREDICTION, "Yahoo Finance"),
            (SERVICENOW_LIST, "MarketWatch"),
            (IRAN_OUTLOOK, "CNBC"),
            (WALL_STREET_OUTLOOK, "Bloomberg"),
            ("Apple shares will trade at this price by the end of 2028", "Yahoo Finance"),
            ("Microsoft stands out on this list of stocks to buy in 2027", "MarketWatch"),
            ("Will the Cuba conflict end in 2027? Why analysts see a long standoff", "CNBC"),
            ("Prediction: Tesla stock will hit this price target in 2027", "Yahoo Finance"),
        ]
        for title, source in junk:
            self.assertTrue(
                live.low_value_headline(title) or live.clickbait_headline(title) or live.explainer_headline(title),
                title,
            )
            self.assertFalse(live.us_market_story(title, source), title)

    def test_hard_market_reports_and_iran_denial_are_kept(self):
        keep = [
            (STOCK_CLOSE, "MarketWatch"),
            (IRAN_DENIAL, "BBC"),
            ("U.S. Stocks Slide as Rising Iran Tensions End Year on Dour Note", "WSJ"),
            ("American Airlines pauses Cuba flights until at least Jan. 2, following post-attack ban by FAA", "CNBC"),
        ]
        for title, source in keep:
            self.assertTrue(live.us_market_story(title, source), title)
            summary = live.make_summary(title)
            self.assertEqual(live.summary_quality_problems(summary, title, source), [], title)
            self.assertLessEqual(len(summary), live.SUMMARY_LIMIT)
        denial = live.make_summary(IRAN_DENIAL)
        self.assertIn("Nothing imminent", denial)
        self.assertIn("Iran", denial)
        self.assertIn("Trump says", denial)
        close = live.make_summary(STOCK_CLOSE)
        self.assertTrue("stocks" in close.lower() or "nasdaq" in close.lower())
        self.assertTrue("lower" in close.lower() or "2026" in close)
        self.assertLessEqual(len(close), live.SUMMARY_LIMIT)
        self.assertFalse(close.endswith("…") or "..." in close)

    def test_question_plus_explainer_is_not_cut_down_to_the_question(self):
        self.assertTrue(live.summary_incomplete("Will the Iran war end in 2027?", IRAN_OUTLOOK))
        self.assertTrue(live.summary_quality_problems("Will the Iran war end in 2027?", IRAN_OUTLOOK, "CNBC"))
        summary = live.make_summary(IRAN_OUTLOOK)
        self.assertNotEqual(summary, "Will the Iran war end in 2027?")

    def test_cached_long_post_and_junk_headlines_are_fixed_on_refresh(self):
        stale_post = {
            "text": CUBA_ORDER[:280],
            "full_text": CUBA_ORDER,
            "summary": CUBA_ORDER_DUMP,
            "source": "Truth Social",
            "tag": "important",
        }
        polished = live.polish_trump(stale_post)
        self.assertNotEqual(polished["summary"], CUBA_ORDER_DUMP)
        self.assertLess(len(polished["summary"]), len(CUBA_ORDER_DUMP) // 2)
        self.assertIn("Cuba", polished["summary"])
        self.assertIn("illegally", polished["summary"].lower())
        self.assertEqual(
            live.summary_quality_problems(polished["summary"], CUBA_ORDER, "Truth Social"),
            [],
        )

        for title, source in (
            (NVDA_PREDICTION, "Yahoo Finance"),
            (SERVICENOW_LIST, "MarketWatch"),
            (IRAN_OUTLOOK, "CNBC"),
        ):
            stale = {
                "title": title,
                "summary": "Will the Iran war end in 2027?" if title == IRAN_OUTLOOK else title,
                "source": source,
                "link": "https://example.com/story",
            }
            polished_headline = live.polish_headline(stale)
            self.assertFalse(
                live.us_market_story(
                    polished_headline["title"],
                    polished_headline["source"],
                    polished_headline["link"],
                ),
                title,
            )
        self.assertGreaterEqual(live.SUMMARY_V, 6)

    def test_negation_and_existing_safeguards_still_hold(self):
        kept = live.make_summary(NOT_ATTACK)
        self.assertIn("not", kept.lower())
        export = live.make_summary(EXPORT)
        self.assertIn("not", export.lower())
        denial = live.make_summary(WAR_PORN_DENIAL)
        self.assertIn("FAKE NEWS", denial.upper())
        self.assertTrue(live.summary_drops_negation("The United States did attack Cuba.", NOT_ATTACK))
        as_if = "Stocks fell, as if the Fed had already hiked, after the jobs report."
        self.assertIn("as if", live.make_summary(as_if).lower())
        self.assertIsNone(live.trump_tag(WAR_PORN_DENIAL))
        self.assertEqual(live.trump_tag(TARIFF_DENIAL), "bearish")


ILLEGAL_TARIFFS = (
    "A federal court says President Trump illegally imposed a tariff on China "
    "after a months-long fight over emergency trade powers"
)
UNLAWFUL_CHIPS = (
    "Prosecutors say the firm unlawfully moved chip equipment to China after export controls "
    "were tightened last month and investigators opened a wider trade probe"
)
ALLEGED_LOSSES = (
    "The company allegedly hid losses from investors before the Nasdaq selloff and the SEC opened a probe"
)
DENIES_TARIFFS = "Trump denies the US will raise tariffs on China after reports of a new trade fight"
QUOTED_GOLD = "'Is the dollar too strong?' Gold slides over 1% as traders weigh a Fed hike"
QUOTED_NASDAQ = "'Is this the top?' Nasdaq falls 3%"
QUOTED_NASDAQ_TAIL = "Nasdaq falls 3% as traders ask 'Is this the top?'"
WILL_2027 = "Will Nvidia stock hit this price in 2027?"


class TestJan1MeaningAndQuotedQuestions(unittest.TestCase):
    def test_long_lines_keep_illegally_unlawfully_allegedly_and_denies(self):
        cases = [
            (ILLEGAL_TARIFFS, "illegally"),
            (UNLAWFUL_CHIPS, "unlawfully"),
            (ALLEGED_LOSSES, "allegedly"),
            (DENIES_TARIFFS, "denies"),
        ]
        for source, word in cases:
            fitted = live._fit_summary_limit(source, source)
            summary = live.make_summary(source)
            polished = live.polish_headline({
                "title": source,
                "summary": source.replace(word + " ", ""),
                "source": "Reuters",
                "link": "https://www.reuters.com/world/us/tariffs",
            })
            self.assertIn(word, fitted.lower(), fitted)
            self.assertIn(word, summary.lower(), summary)
            self.assertIn(word, polished["summary"].lower(), polished["summary"])
            self.assertFalse(live.summary_drops_meaning(summary, source), summary)
            self.assertTrue(
                live.summary_drops_meaning(source.replace(word + " ", ""), source),
                source,
            )
            self.assertTrue(
                live.summary_quality_problems(source.replace(word + " ", ""), source, "Reuters")
            )

    def test_quoted_question_market_reports_are_kept(self):
        keep = [
            (QUOTED_GOLD, "Reuters"),
            (QUOTED_NASDAQ, "CNBC"),
            (QUOTED_NASDAQ_TAIL, "CNBC"),
            ("'Nothing imminent' planned against Iran, Trump says after reports he was weighing strikes", "BBC"),
        ]
        for title, source in keep:
            self.assertFalse(title.endswith("?"), title)
            self.assertTrue(live.us_market_story(title, source), title)
            summary = live.make_summary(title)
            self.assertTrue(summary)
            self.assertFalse(live.summary_drops_meaning(summary, title), summary)

    def test_question_and_prediction_titles_are_still_dropped(self):
        drop = [
            (IRAN_OUTLOOK, "CNBC"),
            (WILL_2027, "Yahoo Finance"),
            ("Will the Cuba conflict end in 2027? Why analysts see a long standoff", "CNBC"),
            (NVDA_PREDICTION, "Yahoo Finance"),
        ]
        for title, source in drop:
            self.assertFalse(live.us_market_story(title, source), title)

    def test_cached_meaning_and_quoted_question_items_refresh(self):
        stale = {
            "title": ILLEGAL_TARIFFS,
            "summary": "A federal court says President Trump imposed a tariff on China",
            "source": "Reuters",
            "link": "https://www.reuters.com/world/us/tariffs",
        }
        polished = live.polish_headline(stale)
        self.assertIn("illegally", polished["summary"].lower())
        self.assertTrue(live.us_market_story(polished["title"], polished["source"], polished["link"]))

        quoted = {
            "title": QUOTED_GOLD,
            "summary": QUOTED_GOLD,
            "source": "Reuters",
            "link": "https://www.reuters.com/markets/gold",
        }
        polished_quoted = live.polish_headline(quoted)
        self.assertTrue(
            live.us_market_story(
                polished_quoted["title"],
                polished_quoted["source"],
                polished_quoted["link"],
            )
        )
        self.assertGreaterEqual(live.SUMMARY_V, 6)


MULTI_PUTIN = (
    "Putin released 1,000 prisoners after the Abu Dhabi talks with Ukraine. "
    "Putin said the remaining prisoner swap is not finished this week. "
    "President DONALD J. TRUMP"
)
FIRST_PUTIN = "Putin released 1,000 prisoners after the Abu Dhabi talks with Ukraine."
LONG_CLOSE = (
    "Dow, S&P 500 and Nasdaq close lower as rising Iran tensions, hotter oil prices, "
    "a stronger dollar, and weaker chip stocks end a turbulent 2026 session on a very down note for Wall Street"
)


class TestJan1LongLinesAndMeaningScope(unittest.TestCase):
    def test_later_sentence_negation_does_not_reject_sentence_one_summary(self):
        self.assertFalse(live.summary_drops_meaning(FIRST_PUTIN, MULTI_PUTIN))
        self.assertFalse(live.summary_drops_negation(FIRST_PUTIN, MULTI_PUTIN))
        self.assertEqual(live.summary_quality_problems(FIRST_PUTIN, MULTI_PUTIN, "Truth Social"), [])
        summary = live.make_summary(MULTI_PUTIN)
        self.assertTrue(summary)
        self.assertNotEqual(summary, MULTI_PUTIN)
        self.assertLess(len(summary), len(MULTI_PUTIN))
        self.assertFalse(live.summary_too_long(summary))
        self.assertIn("prisoner", summary.lower())
        self.assertEqual(live.summary_quality_problems(summary, MULTI_PUTIN, "Truth Social"), [])

        stale = {
            "text": MULTI_PUTIN[:280],
            "full_text": MULTI_PUTIN,
            "summary": MULTI_PUTIN,
            "source": "Truth Social",
            "tag": "important",
        }
        polished = live.polish_trump(stale)
        self.assertNotEqual(polished["summary"], MULTI_PUTIN)
        self.assertTrue(polished["summary"])
        self.assertFalse(live.summary_too_long(polished["summary"]))
        self.assertEqual(
            live.summary_quality_problems(polished["summary"], MULTI_PUTIN, "Truth Social"),
            [],
        )

    def test_failed_meaning_check_does_not_keep_the_long_original(self):
        cut = "The United States did attack Cuba after a long fight over the island and the surrounding waters"
        source = "The United States did not attack Cuba after a long fight over the island and the surrounding waters."
        self.assertTrue(live.summary_drops_meaning(cut, source) or live.summary_drops_negation(cut, source))
        polished = live.polish_headline({
            "title": source,
            "summary": cut,
            "source": "CNBC",
            "link": "https://www.cnbc.com/cuba",
        })
        self.assertNotEqual(polished["summary"], cut)
        self.assertTrue(polished["summary"])
        self.assertIn("not", polished["summary"].lower())
        self.assertFalse(live.summary_too_long(polished["summary"]))
        self.assertFalse(live.summary_drops_meaning(polished["summary"], source))

    def test_too_long_headline_is_shortened_or_dropped(self):
        self.assertTrue(live.summary_too_long(LONG_CLOSE))
        summary = live.make_summary(LONG_CLOSE)
        if summary:
            self.assertFalse(live.summary_too_long(summary), summary)
            self.assertTrue("Nasdaq" in summary or "stocks" in summary.lower() or "Dow" in summary)
        polished = live.polish_headline({
            "title": LONG_CLOSE,
            "summary": LONG_CLOSE,
            "source": "MarketWatch",
            "link": "https://www.marketwatch.com/story/close",
        })
        if polished["summary"]:
            self.assertFalse(live.summary_too_long(polished["summary"]), polished["summary"])
        else:
            self.assertEqual(polished["summary"], "")
        self.assertGreaterEqual(live.SUMMARY_V, 7)

    def test_earlier_safeguards_still_hold_after_scope_fix(self):
        self.assertIn("illegally", live.make_summary(
            "A federal court says President Trump illegally imposed a tariff on China "
            "after a months-long fight over emergency trade powers"
        ).lower())
        self.assertTrue(live.us_market_story(
            "'Is the dollar too strong?' Gold slides over 1% as traders weigh a Fed hike",
            "Reuters",
        ))
        self.assertIn("FAKE NEWS", live.make_summary(WAR_PORN_DENIAL).upper())
        self.assertIn("as if", live.make_summary(
            "Stocks fell, as if the Fed had already hiked, after the jobs report."
        ).lower())
        self.assertFalse(live.sane_source("what do analysts believe?"))
        self.assertIn("not", live.make_summary(NOT_ATTACK).lower())


if __name__ == "__main__":
    unittest.main()
