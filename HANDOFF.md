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
| `docs/` | Static GitHub Pages site and PWA. Pages: `index.html` (GEX levels), `bias.html`, `calendar.html`, `companies.html`, `research.html`, `surfaces.html`. Also `style.css`, `quotes.js`, `chart-utils.js`, `trade-utils.js`, `livebar.js`, `nowbar.js`, `sw.js`, `manifest.webmanifest`, icons. Nav order on every page: GEX levels, Daily bias, Calendar, Company news, Research, 3D views. |
| `docs/data/` | JSON the site reads: `levels.json`, `chain_compact.json`, `history.json`, `live.json`, `bias.json`, `calendar.json`, `companies.json`, `score.json`, `reactions.json`. |
| `engine/` | Python scripts. `update_levels.py` builds daily levels. `gex.py` does the gamma math and Yahoo options pull. `refresh_live.py` updates live notes, bias, calendar, and companies. `live.py`, `bias.py`, `econ.py`, `companies.py`, `score.py` do those pieces. `probe.py`, `probe_worker.py`, and `sample_ttwo.py` are source checks. |
| `.github/workflows/` | `update.yml` runs `engine/update_levels.py` on weekdays (11:30, 22:00, 22:30 UTC). `live.yml` runs `engine/refresh_live.py` every 5 minutes. `probe.yml` runs the probe scripts. All three commit results back to `main`. |
| `worker/worker.js` | Cloudflare Worker that fetches Yahoo data for the site (quotes, charts, search, news). Used by `docs/livebar.js` and `docs/research.html`. |
| `grok/` | Grok Bot notes. Rules in `README.md`, entries in `x-notes.md`. |
| `probe/` | Saved probe output from the Probe sources workflow. |
| `requirements.txt` | `yfinance` and `pandas`. |

`README.md` is a short project blurb. The live job (`.github/workflows/live.yml`) runs every 5 minutes.

## Current known issues / next up

- **Research only (2026-12-28): GEXdar vs MNQ-levels.** Do **not** change the live GEX formula. Both Grok Bot and Claude must agree before any live formula change, and Keyaan approves live formula changes. Morning 0DTE-only zero-gamma was 679.52 QQQ (~3 MNQ pts below GEXdar G-Flip 679.59); walls did not match. See the 2026-12-28 Handoff Log entry.
- **(FIXED 2026-12-23) GEX audit bugs.** Spot fetch now drops NaN daily rows and falls back to 1m/5m bars, quotes, and the last valid close. Junk flat-IV pre-market chains are rejected and the previous `levels.json` is kept. 0DTE uses America/New_York time, hours-to-16:15 ET, post-close exclusion, and symmetric IV. The site warns when levels are from a prior session, and the heatmap / $2 bucket labels match what is plotted.
- After the 2026-12-23 morning failure, `docs/data/levels.json` was still stamped `2026-12-22 18:02` ET. The next successful **Update levels** run should refresh it.
- `grok/x-notes.md` has no entries yet.
- Keyaan said NOT to build the Tonight page.
- Cloudflare Worker (`worker/worker.js`) must be redeployed for `/summary` crumb retry, `/quote` daily-change fields, and research.html quote fallbacks to take effect on the live site. GitHub Pages only serves `docs/`.


## Handoff Log

Newest first. Copy this shape for each new entry:

```
### YYYY-MM-DD — Agent name
- Changed:
- Files:
- Still open:
```

### 2026-12-28 — Grok Bot (GEXdar vs MNQ-levels research)
- Changed: Research-only comparison of a GEXdar MNQ 5m screenshot (~2:19 PM ET Mon Dec 28, 2026) against our `docs/data/levels.json` morning snapshot (`2026-12-28 07:11` ET, Yahoo QQQ <=45d OI GEX). **Do NOT change the live GEX formula.** Both Grok Bot and Claude must agree before any live formula change, and Keyaan approves live formula changes. No code or engine files were edited.
  - Screenshot caveat: the right edge cuts the last digit of 4 labels; partial glyphs were read as 2, 8, 1, 7.
  - GEXdar: Call Wall ▲ `28322` (~QQQ 681.88, nearest strike 682); Call Wall ▲▲▲ `28288` (~QQQ 681.07, nearest strike 681); G-Flip `28226.75 (679.59)` — implies QQQ-to-MNQ spot ratio `41.53497` (our site ratio `41.5325`); Put Wall ▼▼ `28160.50` (~QQQ 678.00, strike 678); Major Wall, IV Put 2 · Major, Put Wall ▼▼▼ `28111` (~QQQ 676.80, nearest strike 677); Put Wall ▼ `28077` (~QQQ 675.99, strike 676).
  - Ours at 07:11 ET: Call Walls 685 (`28449.76`), 681 (`28283.63`), 690, 700; Put Walls 680 (`28242.10`), 675 (`28034.44`), 550, 620; King 680 (`28242.10`); G-Flip 678.11 (`28163.53`) — ~63 MNQ pts below GEXdar.
  - Findings on morning `chain_compact.json`: no public GEXdar docs, website, GitHub, or X posts; GEXdar's exact wall formula and triangle tier rules are unpublished. **0DTE-only zero-gamma** came out to **679.52 QQQ** (~3 MNQ pts below GEXdar's `679.59`), vs `679.43` (0DTE+1DTE) and `678.09`/`678.11` (all expiries <=45d). One snapshot lead, not proof. Yahoo's 0DTE put IVs below spot are broken (~1.5–3%); replacing them with ATM IV moved the 0DTE flip to `678.43` (farther from `679.59`). Walls did not match GEXdar using all-expiry OI GEX, 0DTE GEX, or raw OI on the morning chain (`chain_compact.json` has no intraday volume; the screenshot is 2:19 PM ET after QQQ dropped to ~678).
- Files: `HANDOFF.md`
- Still open: Research only. Live GEX formula stays unchanged unless Grok Bot and Claude both agree and Keyaan approves. Claude to review this comparison. Open PR #13 also edits `HANDOFF.md` (24/7 news task); keep both notes if merging. Do not merge until Claude reviews.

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
