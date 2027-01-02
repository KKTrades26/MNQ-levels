# Handoff

Shared notes for Claude and Grok Bot. Read this before changing the repo so the two of you do not overwrite each other.

## How to use this file (Claude and Grok Bot)

1. Read this file, including the latest Handoff Log entries, before you edit anything.
2. Check `git status`, recent commits on `main`, and open pull requests. If the other agent already touched a file, work from that version.
3. Do not push to `main`. Use a branch and open a pull request.
4. Leave `docs/data/` alone unless you are fixing the engine. GitHub Actions rewrite those JSON files and commit them as `levels-bot`.
5. Grok Bot: follow `grok/README.md` for X/news notes. Only edit files inside `grok/` unless Keyaan asks for something else.
6. When you finish, add a short dated entry at the top of the Handoff Log: what you changed, files touched, and anything still open.

## MERGE RULE (from Keyaan, 2026-12-23) - applies to every agent
- **Never merge your own pull request.** Open it and stop. Claude reviews it and merges it.
- Do not push to `main` and do not enable auto-merge.
- Before you stop, write in the pull request what you changed and which files.
- Exception: none. If unsure, leave the pull request open and tell Keyaan.

## GEX Formula A5 backtest for Claude to verify (2026-12-24)

- `grok/gex-backtest/` has the winning GEX backtest: **Formula A5 (`UnifiedCent50_Flip30_Exp14_Vanna2_K15_Vex7_MNQ`), QQQ-only**. Start with `grok/gex-backtest/README.md` for the spec, the 7-year stats, the free data download, and how to re-run `run_wave6_oos_duel.py`.
- This is for checking only. No live formula or site code changes. Keyaan approves any live formula change himself.
- The X / tweets feed page is cancelled (Keyaan). Do not build it.

## Project overview

Daily MNQ gamma levels from free delayed QQQ options data. The live site is [https://kktrades26.github.io/MNQ-levels/](https://kktrades26.github.io/MNQ-levels/).

| Path | What it is |
| --- | --- |
| `docs/` | Static GitHub Pages site and PWA. Pages: `index.html` (GEX levels), `bias.html`, `calendar.html`, `companies.html`, `research.html`, `portfolio.html`, `surfaces.html`. Also `style.css`, `portfolio.css`, `quotes.js`, `chart-utils.js`, `trade-utils.js`, `research-utils.js`, `portfolio-utils.js`, `portfolio-crypto.js`, `livebar.js`, `nowbar.js`, `sw.js`, `manifest.webmanifest`, icons. Nav order on every page: GEX levels, Daily bias, Calendar, Company news, Research, Portfolio, 3D views. |
| `docs/data/` | JSON the site reads: `levels.json`, `chain_compact.json`, `history.json`, `live.json`, `bias.json`, `calendar.json`, `companies.json`, `score.json`, `reactions.json`. |
| `engine/` | Python scripts. `update_levels.py` builds daily levels. `gex.py` does the gamma math and Yahoo options pull. `refresh_live.py` updates live notes, bias, calendar, and companies. `live.py`, `bias.py`, `econ.py`, `companies.py`, `score.py` do those pieces. `probe.py`, `probe_worker.py`, and `sample_ttwo.py` are source checks. |
| `.github/workflows/` | `update.yml` runs `engine/update_levels.py` on weekdays (11:30, 22:00, 22:30 UTC). `live.yml` runs `engine/refresh_live.py` every 5 minutes. `probe.yml` runs the probe scripts. All three commit results back to `main`. |
| `worker/worker.js` | Cloudflare Worker that fetches Yahoo data for the site (quotes, charts, search, news). Used by `docs/livebar.js` and `docs/research.html`. |
| `worker/portfolio-sync.js` | Optional free Cloudflare Worker + KV for encrypted Portfolio sync. Setup: `worker/PORTFOLIO-SYNC-SETUP.md`. The page works without it. |
| `grok/` | Grok Bot notes. Rules in `README.md`, entries in `x-notes.md`. |
| `probe/` | Saved probe output from the Probe sources workflow. |
| `requirements.txt` | `yfinance` and `pandas`. |

`README.md` is a short project blurb. The live job (`.github/workflows/live.yml`) runs every 5 minutes, 24/7.

## Current known issues / next up

- Cloudflare Worker `mnq-live-cron` (`worker/live-cron.js`) still needs Keyaan to deploy it and add a `GITHUB_TOKEN` secret. Until then, live updates rely on GitHub's `*/5 * * * *` cron, which can lag. Setup steps are in `worker/README.md`.
- Forex Factory news (`forexfactory.com/news`) has no public RSS/JSON and is blocked by a Cloudflare challenge from GitHub runners and from a Worker fetch. Daily bias headlines therefore use the free wire-style sources FF aggregates, filtered to US market-moving stories. GitHub Models was retired on 2026-07-30, so summaries are faithful shortened originals, with optional Workers AI only if Cloudflare secrets already exist. A summary that invents facts, ends in an ellipsis, cuts off mid-thought, drops a denial or negation, runs long, or has a junk source label is replaced or dropped. Do not cut a sentence at `as though` / `as if`. Neutral personal Trump media denials stay hidden unless they also announce a market action. Drop predictions, stock-listicles, year-ahead outlooks, and question-plus-explainer headlines. Keep real reports that only quote a question. Compression may drop filler only: never drop negations, illegally/unlawfully, allegedly, denies, not, no, or other meaning-carrying words. Every headline and Trump post must be one short complete line. A line flagged by `summary_too_long` is shortened safely or dropped, never shown long. Meaning checks only look at the sentence the summary came from. If no safe short line exists, drop the item and never keep the long original. Cached `live.json` items are re-summarized and re-filtered on the next refresh (`summary_v` 7). Do not bypass Forex Factory.
- Open PRs #13 and #14 also edit `HANDOFF.md`. If those land with this change, keep every note.
- **(FIXED 2026-12-23) GEX audit bugs.** Spot fetch now drops NaN daily rows and falls back to 1m/5m bars, quotes, and the last valid close. Junk flat-IV pre-market chains are rejected and the previous `levels.json` is kept. 0DTE uses America/New_York time, hours-to-16:15 ET, post-close exclusion, and symmetric IV. The site warns when levels are from a prior session, and the heatmap / $2 bucket labels match what is plotted.
- After the 2026-12-23 morning failure, `docs/data/levels.json` was still stamped `2026-12-22 18:02` ET. The next successful **Update levels** run should refresh it.
- `grok/x-notes.md` has no entries yet.
- Keyaan said NOT to build the Tonight page.
- Cloudflare Worker (`worker/worker.js`) must be redeployed for `/summary` crumb retry, `/quote` daily-change fields, and research.html quote fallbacks to take effect on the live site. GitHub Pages only serves `docs/`.
- Yahoo `MNQ=F` / `NQ=F` 1-minute bars and quotes can freeze while QQQ stays current. The live bar still prefers MotiveWave at `127.0.0.1:8765/price`, then uses the freshest of Yahoo and the free CNBC `@ND.1` Nasdaq futures quote. The live job falls back to CNBC 1-minute bars, keeps the last good sessions with their original timestamp, and the health check fails on empty sessions or stale prices while Globex is open. Health checks skip the 17:00–18:00 ET halt, weekends, CME holidays, and a short grace after the 18:00 ET reopen. CNBC settlement quotes can stamp `last_time` as midnight; that is not a real trade time. No Worker redeploy and no new secrets.
- **(FIXED 2026-12-31) Daily bias session notes wiped after the New Year close.** After 6 PM ET on Dec 31, CNBC printed halt/holiday bars at 17:40 and 18:01 even though Globex stayed closed until Sunday Jan 3 18:00 ET. `session_start()` treated 18:01 as a new session, `sessions()` found fewer than 3 bars, and the successful-price path wrote `sessions: []` over the saved notes. Closed-market bars are dropped, last-session notes stay up through the halt, weekends, and holidays, and the first live run recovers empty notes from git history or rebuilds them from the last real bars. News still updates 24/7.


## Handoff Log

Newest first. Copy this shape for each new entry:

```
### YYYY-MM-DD — Agent name
- Changed:
- Files:
- Still open:
```

### 2027-01-02 — Grok Bot (Portfolio backup, login errors, create-login layout)
- Changed: The backup box is full width with the label above it. Login errors such as a short passcode or a taken username show in the site bearish color, a bit larger, right under the login button. Create-login fields line up on one row, including Passcode again. Did not edit `docs/data/`. No GEX formula change.
- Files: `docs/portfolio.html`, `docs/portfolio.css`, `docs/portfolio.js`, `docs/sw.js`, `tests/test_portfolio_utils.js`, `HANDOFF.md`
- Still open: Owner must deploy `mnq-portfolio-sync` if he wants PC/phone sync. Do not merge until Claude reviews.

### 2027-01-02 — Grok Bot (Portfolio sync hash compare)
- Changed: The sync Worker now compares the stored write hash in constant time, so a wrong passcode check does not leak timing. Login and save still reject a bad token. Did not edit `docs/data/`. No GEX formula change.
- Files: `worker/portfolio-sync.js`, `tests/test_portfolio_sync.mjs`, `HANDOFF.md`
- Still open: Owner must deploy `mnq-portfolio-sync` if he wants PC/phone sync. Do not merge until Claude reviews.

### 2027-01-02 — Grok Bot (Portfolio page, Research deep link, optional username sync)
- Changed: Added a Portfolio page that saves holdings on the device, with add/edit/remove/undo, USD/CAD display, value tiles, a 4-rule rating, allocation donut, Research tags and chips, QQQ comparison when a buy date exists, daily value snapshots, and copy/paste backup. Clicking a holding opens `research.html?s=TICKER`. Research now reads `?s=`, shows a Your position strip from local holdings, and shows the buy-again zone. Optional PC/phone sync uses a username + passcode with **I have a login** and **Create a login**. Username is 3–20 letters/numbers/underscore, stored lowercased. Passcode is 12–128 characters, typed twice on create. The passcode never leaves the browser. The Worker stores username, hashed write token, and AES-GCM ciphertext only. Taken usernames return `That username is taken`. Login and create are rate limited. Nobody can reset a forgotten passcode. Sync stays off until the owner deploys the Worker and pastes its URL. Did not edit `docs/data/`. No GEX formula change. Quote Worker redeploy is not required for this page.
- Files: `docs/portfolio.html`, `docs/portfolio.js`, `docs/portfolio.css`, `docs/portfolio-utils.js`, `docs/portfolio-crypto.js`, `docs/portfolio-config.js`, `docs/research.html`, `docs/research-utils.js`, `docs/index.html`, `docs/bias.html`, `docs/calendar.html`, `docs/companies.html`, `docs/surfaces.html`, `docs/sw.js`, `worker/portfolio-sync.js`, `worker/wrangler-portfolio-sync.jsonc`, `worker/PORTFOLIO-SYNC-SETUP.md`, `tests/test_portfolio_utils.js`, `tests/test_portfolio_crypto.js`, `tests/test_portfolio_sync.mjs`, `tests/test_trade_utils.js`, `tests/test_gamma_map.js`, `tests/test_research_utils.js`, `.github/workflows/test.yml`, `HANDOFF.md`
- Still open: Owner must deploy `mnq-portfolio-sync` on his own Cloudflare account if he wants PC/phone sync. Do not merge until Claude reviews. Open PRs #13 and #14 also edit `HANDOFF.md`; keep every note if they land together.

### 2027-01-01 — Grok Bot (Daily bias drop long lines and scope meaning checks)
- Changed: After PR #26, `run()` logged a `summary_too_long` headline and still kept it, so a long line could show again. Those items are now shortened safely, and dropped if no safe short complete line exists. `summary_drops_meaning` also treated any later sentence that shared two words as the source, so a correct first-sentence summary failed when a later sentence said not/no/alleged and the long original stayed. Meaning and denial checks now use only the sentence the summary came from. A failed check falls back to a safe short line or drops the item. Cached items refresh on the next update. Denial, illegally/claim-word, `as though`, quoted-question, and source-label safeguards stay. News still updates 24/7. Did not edit `docs/data/`. No Worker redeploy. No GEX formula change.
- Files: `engine/live.py`, `tests/test_news_quality.py`, `HANDOFF.md`
- Still open: Next live job must rewrite `live.json`. Do not merge until Claude reviews. Open PRs #13 and #14 also edit `HANDOFF.md`; keep every note if they land together.

### 2027-01-01 — Grok Bot (Daily bias meaning words and quoted questions)
- Changed: After PR #25, the shortener could delete `illegally` from a long line, so “illegally imposed tariffs” became “imposed tariffs”. `_drop_light_modifiers` now drops filler only, and summaries are rejected when they lose negations, illegally/unlawfully, allegedly, denies, not, no, or similar claim words. Headline filtering no longer hides every title that contains `?`. Real reports that quote a question stay, including gold/dollar and Nasdaq lines. True question or prediction titles, and question-plus-explainer outlooks, still drop. Cached items refresh on the next update. Existing denial, `as though`, and source-label safeguards stay. News still updates 24/7. Did not edit `docs/data/`. No Worker redeploy. No GEX formula change.
- Files: `engine/live.py`, `tests/test_news_quality.py`, `HANDOFF.md`
- Still open: Next live job must rewrite `live.json`. Do not merge until Claude reviews. Open PRs #13 and #14 also edit `HANDOFF.md`; keep every note if they land together.

### 2027-01-01 — Grok Bot (Daily bias short hard-news lines)
- Changed: At 9:49 AM ET on Jan 1, Daily bias showed a 395-character first-person Trump post and three low-value headlines. The Cuba Communist Control Act post is one long sentence, `_shorten_complete` only cuts a few clause separators, and `_best_complete_summary` then kept the too-long leftover. Summaries now drop boast openers and bill-label asides, compress a long sentence to one complete line of at most 120 characters, and refuse a too-long fallback when a shorter faithful line exists. Headline filters now drop `Prediction:` / price-call pieces, `this list of stocks` recoveries, `risks to watch` outlooks, and titles with a question plus a Why-experts explainer. Real closes and reports such as “Nothing imminent planned against Iran, Trump says…” stay. Denials, negations, attribution, and the `as though` / source-label safeguards stay. Cached items are re-summarized and re-filtered on the next refresh. News still updates 24/7. Did not edit `docs/data/`. No Worker redeploy. No GEX formula change.
- Files: `engine/live.py`, `tests/test_news_quality.py`, `HANDOFF.md`
- Still open: Next live job must rewrite `live.json`. Do not merge until Claude reviews. Open PRs #13 and #14 also edit `HANDOFF.md`; keep every note if they land together.

### 2026-12-31 — Grok Bot (Daily bias last-session notes across the holiday close)
- Changed: After 5:40 PM ET, `docs/data/live.json` still had five Dec 31 session notes. At 6:04 PM ET a CNBC bar stamped 18:01 made `session_start()` open a new Globex session even though CME equity futures were closed for New Year's Day. The new session had fewer than 3 bars, `ok.prices` stayed true, and the live job wrote empty sessions over the saved notes. The same closed-market prints also moved `last_bar_et`, `last_price_et`, and `score.json` `updated_et` to 18:01. The live job now drops bars and quote stamps outside Globex hours, keeps the last real session through the 5–6 PM halt, weekends, and holidays, labels those notes as the last session, and never marks them live. If saved sessions are already empty, the next run recovers them from git history or rebuilds them from the last in-session bars. Score windows that start during the halt or holiday evening are skipped. News still updates 24/7. Did not edit `docs/data/`. No Worker redeploy. No GEX formula change.
- Files: `engine/live.py`, `engine/mnq_feed.py`, `engine/health.py`, `engine/score.py`, `docs/bias.html`, `docs/livebar.js`, `docs/sw.js`, `.github/workflows/live.yml`, `.github/workflows/update.yml`, `tests/test_session_notes.py`, `tests/test_stale_price.py`, `tests/test_live_price.js`, `tests/test_gamma_map.js`, `HANDOFF.md`
- Still open: Next live job must rewrite `live.json` and `score.json`. Do not merge until Claude reviews. Open PRs #13 and #14 also edit `HANDOFF.md`; keep every note if they land together.

### 2026-12-31 — Grok Bot (Daily bias denial summaries and short Trump lines)
- Changed: The 4:20 PM ET Truth Social denial was summarized as “The story about me receiving graphic war pornography of people and soldiers being vaporized”. `_shorten_complete` cut the first sentence at ` as ` inside `as though`, and `summary_incomplete` treated a leftover `as…` clause as complete, so the FAKE NEWS denial disappeared and the meaning flipped. The same post is a neutral personal media denial that only mentions Iran later, so it is now hidden; bullish, bearish, or truly important posts still show, including a denial that also talks about tariffs. The Putin prisoner post is shortened to one plain line that keeps the 1,000 release and 1,404 swap. New, cached, and optional Workers AI summaries must keep denials/negations, stay short and complete, and cached items refresh on the next live update. Did not edit `docs/data/`. No Worker redeploy. No GEX formula change.
- Files: `engine/live.py`, `tests/test_news_quality.py`, `HANDOFF.md`
- Still open: Next live job must rewrite `live.json`. Do not merge until Claude reviews. Open PRs #13 and #14 also edit `HANDOFF.md`; keep every note if they land together.

### 2026-12-30 — Grok Bot (health check false stale at Globex reopen)
- Changed: The 18:00 ET Update live health check failed because CME equity futures reopen then, so the newest 1-minute bar is still 16:59 from the daily halt. `health.py` treated 18:00 as a normal open session and also read CNBC `@ND.1` `last_time` `2026-12-30T00:00:00.000-0500` as a real trade time. That midnight value is a settlement/date stamp (`last_timedate` `12:00 AM EST`), which is why `last_price_et` became `2026-12-30 00:00`. Freshness checks now skip the daily halt, weekend, CME holiday full closes and early closes, and a 30-minute grace after the 18:00 ET reopen. Mid-session stale bars/prices/score still fail. CNBC midnight stamps are ignored and the live job falls back to the last bar clock. Forex Factory news is still HTTP 403 / Cloudflare with no free RSS, so the dead-feed line stays a warning. Did not edit `docs/data/`. No Worker redeploy. No GEX formula change.
- Files: `engine/mnq_feed.py`, `engine/live.py`, `engine/health.py`, `docs/livebar.js`, `docs/sw.js`, `tests/test_stale_price.py`, `tests/test_live_price.js`, `tests/test_gamma_map.js`, `HANDOFF.md`
- Still open: Next live job must rewrite `live.json` after this lands. Do not merge until Claude reviews.

### 2026-12-30 — Grok Bot (stale MNQ price fallback)
- Changed: Yahoo MNQ futures froze around 2:05 PM ET while QQQ kept moving, `live.json` blanked sessions, and the live bar still said Yahoo (~10m delay) with the browser clock. MotiveWave stays first. The site now picks the freshest free quote from Yahoo or CNBC `@ND.1`, shows the quote's own ET timestamp and age, and warns on the live bar, What to do now box, and 3D views when the print is older than 20 minutes. The live job uses CNBC 1-minute bars when Yahoo bars are missing or stale, keeps the last good sessions and original `last_bar_et`, and writes `last_price` with its quote timestamp. Health check fails during futures hours if sessions are empty or prices/bars/score are stale. Did not edit `docs/data/`. No Worker redeploy.
- Files: `engine/mnq_feed.py`, `engine/live.py`, `engine/quotes.py`, `engine/health.py`, `engine/econ.py`, `engine/update_levels.py`, `docs/livebar.js`, `docs/nowbar.js`, `docs/surfaces.html`, `docs/bias.html`, `docs/style.css`, `docs/sw.js`, site `style.css?v=12` links, `.github/workflows/live.yml`, `.github/workflows/test.yml`, `tests/test_stale_price.py`, `tests/test_live_price.js`, `tests/test_surfaces_utils.js`, `tests/test_research_utils.js`, `tests/test_gamma_map.js`, `HANDOFF.md`
- Still open: Next live job must rewrite `live.json` and `score.json` from CNBC bars. Do not merge until Claude reviews.

### 2026-12-30 — Grok Bot (complete summaries, tags, explainers, company news sources)
- Changed: Daily bias summaries stay complete: no mid-thought cuts, no `p.m.` sentence splits, no trailing live-update dashes, and How/Why explainers are not rewritten as facts. Trump prisoner-exchange posts keep the release/swap. Clear tape moves such as "Tech stocks hit day's lows" and "Nasdaq down sharply" are tagged bearish; rising yields stay bearish and easing yields can tag bullish. Low-value explainers ("How X began", "What we know", "Why has...", Analysis/backgrounders) are dropped from headlines. Company news and Research news keep reliable sources only, using the same exact-name / URL-host matching as `live.py`. Opinion sites, Reddit, and off-ticker filler are dropped. Cached items are corrected on the next refresh. Did not edit `docs/data/`. No Worker redeploy.
- Files: `engine/live.py`, `engine/companies.py`, `docs/research.html`, `docs/research-utils.js`, `docs/companies.html`, `docs/sw.js`, `tests/test_news_quality.py`, `tests/test_calendar_news.py`, `tests/test_site_fixes.py`, `tests/test_research_utils.js`, `tests/test_gamma_map.js`, `HANDOFF.md`
- Still open: Next live job must rewrite `live.json` and `companies.json`. Do not merge until Claude reviews.

### 2026-12-29 — Grok Bot (reliable source name matching)
- Changed: `reliable_source()` no longer substring-matches short publisher tokens such as `ap` and `ft` against the source name plus URL. Publisher names now match exactly or as whole words, and link fallback uses the URL host (`apnews.com`, `ft.com`). Names like Capital Wire, Apple Insider, The Paper, and Google News URLs that merely contain those letters stay dropped. Did not edit `docs/data/`.
- Files: `engine/live.py`, `tests/test_news_quality.py`, `HANDOFF.md`
- Still open: Next live job must rewrite `live.json`. Do not merge until Claude reviews.

### 2026-12-29 — Grok Bot (accurate news summaries and source labels)
- Changed: Daily bias summaries no longer use keyword templates such as "US attacked Cuba" or "Trump attacked the Fed". Each headline and Trump post is shortened from the original text, then checked so it cannot add key words missing from the source, trail off with an ellipsis, or show a junk source like "what do analysts believe?". BBC titles are no longer split on " - ". Google News uses the RSS source tag. GV Wire mining stories, single-firm stock sales, and off-topic Trump welfare posts are dropped. Rising oil is tagged bearish for MNQ. Cached headlines/posts are re-summarized on the next live refresh. GitHub Models is retired, so this stays $0 with no new secrets. Did not edit `docs/data/`.
- Files: `engine/live.py`, `docs/bias.html`, `docs/sw.js`, `tests/test_calendar_news.py`, `tests/test_news_quality.py`, `tests/test_gamma_map.js`, `HANDOFF.md`
- Still open: Next live job must rewrite `live.json`. Do not merge until Claude reviews.

### 2026-12-29 — Grok Bot (drop clickbait news and duplicate Truth Social posts)
- Changed: Daily bias headlines now keep Forex Factory-style hard US market news only. Opinion/clickbait sources (Motley Fool, Seeking Alpha, Zacks, InvestorPlace, Benzinga, and similar) are dropped, along with question headlines, "Here's why" / "should you buy", investing-club pitches, and listicles. Real reports stay, including the BBC Cuba strike question, Fed, stocks fell, and China chips. Trump posts and headlines are deduped by near-identical text or summary, so two "Trump says US attacked Cuba" Truth Social entries collapse to the newest one. Existing Bullish/Bearish/Important tags and rule-based summaries stay. No paid APIs. Did not edit `docs/data/`.
- Files: `engine/live.py`, `tests/test_calendar_news.py`, `HANDOFF.md`
- Still open: Next live job must rewrite `live.json`. Do not merge until Claude reviews.

### 2026-12-29 — Grok Bot (FF cache + lock cron Worker)
- Changed: Forex Factory calendar JSON is cached for 45 minutes in `docs/data/ff_calendar_cache.json` and reused by the calendar updater, bias page, and health check, so the 5-minute live job does not poll FF four times per run. On a 429 or fetch error, the last cache is kept. The public `/run` route on `worker/live-cron.js` is removed; only the cron trigger can call `workflow_dispatch`. The Worker URL is read-only status.
- Files: `engine/econ.py`, `engine/bias.py`, `worker/live-cron.js`, `worker/README.md`, `tests/test_calendar_news.py`, `tests/test_news_status.js`, `HANDOFF.md`
- Still open: Next live job will write the FF cache. `mnq-live-cron` still needs Keyaan's deploy + `GITHUB_TOKEN`. Do not merge until Claude reviews.

### 2026-12-29 — Grok Bot (FF-style US news, plain summaries, Truth Social)
- Changed: Daily bias news now aims at Forex Factory-style US market stories. FF news HTML is Cloudflare-challenged and has no free RSS/JSON, so the updater uses CNBC, MarketWatch realtime/bulletins, NPR, BBC, NYT Business, Fed press, and Google News US Business, then drops lifestyle pieces such as Dogs of the Dow. Headlines and Trump posts get a short plain-English `summary`, with optional Workers AI if Cloudflare secrets exist and a rule-based fallback. Trump posts come from the trumpstruth.org archive of original Truth Social posts, labeled Truth Social, with Newsmax link-spam and retruths dropped. Bullish/Bearish/Important tags stay. Did not edit `docs/data/`.
- Files: `engine/live.py`, `docs/bias.html`, `docs/sw.js`, site `style.css?v=11` links, `.github/workflows/live.yml`, `tests/test_calendar_news.py`, `tests/test_news_status.js`, `tests/test_gamma_map.js`, `HANDOFF.md`
- Still open: Next live job must rewrite `live.json`. Optional: add Cloudflare AI secrets. `mnq-live-cron` still needs Keyaan's deploy + `GITHUB_TOKEN`. Do not merge until Claude reviews.

### 2026-12-29 — Grok Bot (calendar merge, reliable news, Trump filter)
- Changed: Calendar now merges High-impact USD Forex Factory events into TradingView, so FOMC Meeting Minutes on Wed Dec 30, 2026 at 2:00 PM ET can show on the calendar and red-news timer. If one feed fails, the other feed's events are kept. Live job cron is `*/5 * * * *` (24/7). Added a free Cloudflare Worker cron in `worker/live-cron.js` that triggers `workflow_dispatch` when `live.json` is older than 8 minutes. Site shows news last updated and a stale warning. Headline feeds/filters now keep major geopolitical stories and drop dupes. Trump posts keep only bullish, bearish, or important market posts. Health check fails the live workflow if FF high-impact events are missing or news is stale. Did not edit `docs/data/`.
- Files: `engine/econ.py`, `engine/live.py`, `engine/health.py`, `.github/workflows/live.yml`, `.github/workflows/test.yml`, `worker/live-cron.js`, `worker/wrangler-live-cron.jsonc`, `worker/README.md`, `docs/livebar.js`, `docs/bias.html`, `docs/calendar.html`, `docs/style.css`, `docs/sw.js`, `docs/index.html`, `docs/companies.html`, `docs/research.html`, `docs/surfaces.html`, `tests/test_calendar_news.py`, `tests/test_news_status.js`, `tests/test_gamma_map.js`, `HANDOFF.md`
- Still open: Keyaan must deploy `mnq-live-cron` and add `GITHUB_TOKEN`. Do not merge until Claude reviews. Open PRs #13 and #14 also edit `HANDOFF.md`; keep every note if they land together.

### 2026-12-26 — Grok Bot (Gamma map mobile layout after PR #11)
- Changed: Keyaan's iPhone screenshot matched new Gamma map HTML laid out by the previous 9-column stylesheet. GitHub Pages caches `style.css` for 10 minutes and the pages linked it with no `?v=`, so a phone could mix fresh HTML with stale CSS. The service worker is network-first, not cache-first, but `fetch()` still honored that HTTP cache. The map does not use `display: contents`. PR #11 had also moved the column template off the element and into `repeat(var(--heat-cols))`, so stale CSS wrapped every row. The Gamma map now sets `grid-template-columns` inline with an integer `repeat()`, CSS uses explicit `.cols-N` templates, `style.css?v=9` is linked on every page, and the service worker cache is `mnq-v9` with HTTP-cache bypass. Put Wall / Call Wall / G-Flip and NOW stay on separate lines.
- Files: `docs/index.html`, `docs/style.css`, `docs/sw.js`, `docs/bias.html`, `docs/calendar.html`, `docs/companies.html`, `docs/research.html`, `docs/surfaces.html`, `tests/test_gamma_map.js`, `HANDOFF.md`
- Still open: Do not merge until Claude reviews.

### 2026-12-26 — Grok Bot (Gamma map readability)
- Changed: The GEX heatmap card is now titled Gamma map with subtitle MNQ · QQQ by expiry, so it pairs with the explanation card. Every row shows the MNQ price next to the QQQ strike, with MNQ in bold. Column headers label MNQ, QQQ, each expiry, and Level. The row closest to current MNQ price is highlighted and tagged NOW. Service worker cache bumped so phones pick up the new layout.
- Files: `docs/index.html`, `docs/style.css`, `docs/sw.js`, `tests/test_gamma_map.js`, `HANDOFF.md`
- Still open: Do not merge until Claude reviews.

### 2026-12-25 — Grok Bot (PR #9 review fixes: MotiveWave cooldown, 0DTE labels, live gamma speed)
- Changed: Yahoo fallback ticks no longer ping MotiveWave; a failed/stale probe waits the full 15s cooldown before the next `/price` check. Placeholder 0DTE is omitted from both `levels.json` heatmap buckets and `chain_compact.json` `expiry_buckets`/`bucket_idx`, and the 3D Gamma Y-axis labels are rewritten whenever the live grid is replaced so expiry names stay 1-to-1 with surface rows. Compact contracts are parsed once into typed arrays, and the Price Scenario slider recomputes live Gamma once per input event.
- Files: `docs/livebar.js`, `docs/surfaces-utils.js`, `docs/surfaces.html`, `docs/sw.js`, `engine/update_levels.py`, `tests/test_chain_compact.py`, `tests/test_surfaces_engine.py`, `tests/test_surfaces_utils.js`, `HANDOFF.md`
- Still open: Next scheduled levels job will rewrite `docs/data/levels.json` and `docs/data/chain_compact.json`. Do not merge until Claude reviews.

### 2026-12-25 — Grok Bot (MotiveWave live bridge + live 3D gamma)
- Changed: The levels job now writes `docs/data/chain_compact.json` beside `levels.json` so the browser can reprice Black-Scholes gamma and Gamma Flip. `docs/livebar.js` checks `http://127.0.0.1:8765/price` first (600ms timeout, 5-minute freshness) and silently falls back to the Yahoo Cloudflare feed. `docs/surfaces.html` recomputes the 3D gamma landscape, You-are-here pin, Gamma Flip, hedge strip, and Right now bar from the compact chain when a live price arrives, without resetting camera rotation. Missing compact chain falls back to the static snapshot.
- Files: `engine/update_levels.py`, `docs/livebar.js`, `docs/surfaces-utils.js`, `docs/surfaces.html`, `docs/sw.js`, `tests/test_chain_compact.py`, `tests/test_surfaces_utils.js`, `HANDOFF.md`
- Still open: Next scheduled levels job will write the real `chain_compact.json`. MotiveWave must serve CORS on `127.0.0.1:8765`. Do not merge this PR until Claude reviews it.

### 2026-12-25 — Grok Bot (merge main into A5 shadow test)
- Changed: Merged `origin/main` into `cursor/a5-shadow-test-d4ac` so PR #7 is conflict-free after PR #8. Kept all 3D views v2 / per-expiry Greeks / heatmap fixes and the isolated A5 shadow hook at the end of `engine/update_levels.py`.
- Files: `HANDOFF.md`, `engine/update_levels.py`
- Still open: PR #7 is ready to merge. Live formula stays unchanged unless the 60-day test passes and Keyaan approves.

### 2026-12-25 — Grok Bot (A5 shadow test review fixes)
- Changed: Replaced the A5 git SHA with a SHA-256 content hash so shallow GitHub Actions clones cannot false-flag a mid-test formula change. Cash-session 9:30–16:00 ET stays the pass-rule window; full-day OHLC is logged beside it. Documented that the first 5pm snapshot counts. Report now prints `days_missed`. Snapshots store `contract_count` and `iv_filtered_count`. Added an import-isolation test so `gex.py` and `formula_a5.py` stay decoupled.
- Files: `engine/shadow_a5.py`, `scripts/shadow_report.py`, `docs/data/shadow/README.md`, `tests/test_shadow_a5.py`, `HANDOFF.md`
- Still open: Claude re-reviews PR #7. Live formula stays unchanged unless the 60-day test passes and Keyaan approves.

### 2026-12-25 — Grok Bot (3D views v2, heatmap buckets, per-expiry Greeks)
- Changed: Upgraded `docs/surfaces.html` with a one-line Right now summary, You-are-here pin, Gamma Flip line, and expected-move zone on both 3D surfaces (still drag/zoom, never auto-rotating). Added dealer hedging heat strip, clickable strike table, price scenario slider, skew/term charts, data-health badge, Black-Scholes/GEX readout, Top 5 GEX strikes, and Dealer Greek Matrix. Engine now writes `greek_matrix`, `bs_atm`, `top_gex`, and `zero_dte`. Heatmap empty columns were calendar gaps (Christmas, weekend, New Year) plus a 2w/1m holiday spill: Jan 8 was 15 days from Dec 24, so 2w was blank. Empty buckets are omitted and a holiday-shifted weekly on day 15/16 folds into 2w. Yahoo 25% IV stubs are treated as missing; flat 0DTE 25% rows are left off the volatility surface with a closed/omitted note.
- Files: `docs/surfaces.html`, `docs/surfaces-utils.js`, `docs/index.html`, `docs/style.css`, `docs/sw.js`, `docs/data/levels.json`, `engine/gex.py`, `engine/update_levels.py`, `tests/test_surfaces_engine.py`, `tests/test_surfaces_utils.js`, `HANDOFF.md`
- Still open: Next scheduled levels job will rewrite `docs/data/levels.json`. Localhost cannot call the live quote worker because of CORS; GitHub Pages still can.

### 2026-12-25 — Grok Bot (A5 60-day shadow test)
- Changed: Added an isolated Formula A5 shadow test at the end of the levels job. Live `docs/data/levels.json` is unchanged if the shadow code fails. Snapshots and scores write only under `docs/data/shadow/`. No site pages read those files. Scoring uses the MNQ 1-minute bars the levels job already fetches. Pass rule is locked in `docs/data/shadow/README.md`. On-demand report: `python3 scripts/shadow_report.py`.
- Files: `engine/formula_a5.py`, `engine/shadow_a5.py`, `engine/update_levels.py`, `scripts/shadow_report.py`, `docs/data/shadow/README.md`, `tests/test_shadow_a5.py`, `HANDOFF.md`
- Still open: Claude reviews the PR. Live formula stays unchanged unless the 60-day test passes and Keyaan approves.

### 2026-12-24 — Grok Bot (GEX Formula A5 backtest for Claude)
- Changed: Added `grok/gex-backtest/` with the Formula A5 (QQQ-only) backtest scripts, 7-year report, formula registry, duel results, and a README with the spec, stats, and free data reproduction steps, so Claude can verify and re-run it. Removed the leftover line saying the X feed mockup was not built yet (the X feed is cancelled).
- Files: `grok/gex-backtest/*`, `HANDOFF.md`
- Still open: Claude to verify / re-run the A5 backtest. No live formula change until Keyaan approves.

### 2026-12-24 — Grok Bot (nav reorder, do-now callout, single bias, red-news timer)
- Changed: Reordered the top nav on all 6 pages. Added a live one-line "What to do now" callout on GEX levels that follows the live MNQ price (Balance / Bullish / Bearish, with the stall wall). Daily bias now shows one call only: BALANCE, BULLISH, or BEARISH. Positive gamma between Put Wall 1 and Call Wall 1 is always BALANCE, so the page cannot say Bullish and Balanced together. Added a live red-news countdown on GEX levels and Daily bias from `calendar.json` high-impact US events in America/New_York. Existing `bias.json` fields stay compatible; the page computes the new call in JS.
- Files: `docs/index.html`, `docs/bias.html`, `docs/calendar.html`, `docs/companies.html`, `docs/research.html`, `docs/surfaces.html`, `docs/style.css`, `docs/livebar.js`, `docs/trade-utils.js`, `docs/nowbar.js`, `docs/sw.js`, `tests/test_trade_utils.js`, `HANDOFF.md`
- Still open: Next live job will keep rewriting `docs/data/*.json`. Localhost preview cannot call the live quote worker because of CORS; GitHub Pages still can.

### 2026-12-24 — Claude (Tonight deleted)
- Tonight page mockup and picture deleted at Keyaan's request. Never built. Do not recreate it.

### 2026-12-23 — Grok Bot (site-wide bug fixes + X feed spec)
- Changed: Fixed company-news daily % after skipped Yahoo bars, live MNQ points, and off-ticker headlines. Research page now uses today's quote/1d previous close, shows a retry note when `/summary` fails, and falls back ETF yield fields. Bias uses live MNQ, true VIX day change, same-day morning reports, tighter headlines, and 5-minute wording. 3D Right now boxes name what they measure. Calendar shows US holidays/early closes and combined same-minute moves. Live bar shows ET and delay on all 6 tabs. Added the X/Walter Bloomberg mockup spec.
- Files: `engine/quotes.py`, `engine/companies.py`, `engine/bias.py`, `engine/live.py`, `engine/econ.py`, `worker/worker.js`, `docs/research.html`, `docs/research-utils.js`, `docs/livebar.js`, `docs/companies.html`, `docs/bias.html`, `docs/surfaces.html`, `docs/calendar.html`, `docs/sw.js`, `tests/test_site_fixes.py`, `tests/test_research_utils.js`, `HANDOFF.md`
- Still open: Redeploy the Cloudflare Worker. Next live job will rewrite `docs/data/*.json`. Tonight page stays unbuilt.

### 2026-12-23 — Claude (X feed CANCELLED)
- Keyaan does NOT want the X feed page. It is cancelled and deleted. Do not build it, do not write `docs/data/x_feed.json`, do not propose it again. Also cancelled: the Tonight page.

### 2026-12-23 — Claude (X feed mockup, now cancelled)
- Changed: Reviewed and merged PR #4 (all tests pass, live run verified). Drew the X feed mockup: `mockups/x-feed.png` (also on the design canvas). Fixed workflow save step to auto-resolve data-file conflicts.
- Files: `mockups/x-feed.png`, `mockups/README.md`, `.github/workflows/*.yml`
- Still open: X feed is NOT approved yet. (Cancelled later.) Keyaan still has to paste the new `worker/worker.js` into Cloudflare (Research page uses it).

### 2026-12-23 — Grok Bot (GEX audit fixes)
- Changed: Fixed the four audit bugs. Spot fetch survives NaN/missing Yahoo daily bars. Flat pre-market IV snapshots are skipped. 0DTE clock/IV handling is ET-based and symmetric. Frontend stale warning, heatmap legend, and $2 wall tags are corrected. Removed the junk `2026-12-22 07:03` history/score window. Added unit tests.
- Files: `engine/gex.py`, `engine/update_levels.py`, `docs/index.html`, `docs/surfaces.html`, `docs/chart-utils.js`, `docs/sw.js`, `docs/data/history.json`, `docs/data/score.json`, `tests/test_gex_audit.py`, `tests/test_chart_utils.js`, `HANDOFF.md`
- Still open: Next scheduled levels job should publish a fresh snapshot. Score windows will fully rescore on the next live job.

### 2026-12-23 — Claude (mockups)
- Changed: Added `mockups/` with PNG pictures of the design ideas (see `mockups/README.md`). `tonight.png` is the new AMT + GEX page idea, not built yet.
- Files: `mockups/*`
- Still open: Keyaan said NOT to build the Tonight page. Do not build it. Waiting for his new direction.

### 2026-12-23 — Claude
- Changed: Fixed the NaN QQQ spot crash. `gex.load_yahoo()` now drops empty closes; if none, it keeps the old levels and exits cleanly. Merged PR #1. Fixed "every 30 minutes" wording in two docstrings.
- Files: `engine/gex.py`, `engine/live.py`, `engine/refresh_live.py`, `HANDOFF.md`
- Still open: Next levels run (22:00 UTC) must confirm the fix. Planned: real "Tonight" page (balance zones VAH/POC/VAL from MNQ volume + GEX confluence), waiting for Keyaan's go-ahead.

### 2026-12-23 — Grok Bot
- Changed: Grok Bot connected to repo and created HANDOFF.md.
- Files: `HANDOFF.md`
- Still open: NaN QQQ spot crash in `engine/update_levels.py` (see above). No code changes in this PR.
