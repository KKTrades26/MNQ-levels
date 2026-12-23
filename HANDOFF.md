# Handoff

Shared notes for Claude and Grok Bot. Read this before changing the repo so the two of you do not overwrite each other.

## How to use this file (Claude and Grok Bot)

1. Read this file, including the latest Handoff Log entries, before you edit anything.
2. Check `git status`, recent commits on `main`, and open pull requests. If the other agent already touched a file, work from that version.
3. Do not push to `main`. Use a branch and open a pull request.
4. Leave `docs/data/` alone unless you are fixing the engine. GitHub Actions rewrite those JSON files and commit them as `levels-bot`.
5. Grok Bot: follow `grok/README.md` for X/news notes. Only edit files inside `grok/` unless Keyaan asks for something else.
6. When you finish, add a short dated entry at the top of the Handoff Log: what you changed, files touched, and anything still open.

## Project overview

Daily MNQ gamma levels from free delayed QQQ options data. The live site is [https://kktrades26.github.io/MNQ-levels/](https://kktrades26.github.io/MNQ-levels/).

| Path | What it is |
| --- | --- |
| `docs/` | Static GitHub Pages site and PWA. Pages: `index.html` (GEX levels), `bias.html`, `surfaces.html`, `calendar.html`, `companies.html`, `research.html`. Also `style.css`, `quotes.js`, `livebar.js`, `sw.js`, `manifest.webmanifest`, icons. |
| `docs/data/` | JSON the site reads: `levels.json`, `history.json`, `live.json`, `bias.json`, `calendar.json`, `companies.json`, `score.json`, `reactions.json`. |
| `engine/` | Python scripts. `update_levels.py` builds daily levels. `gex.py` does the gamma math and Yahoo options pull. `refresh_live.py` updates live notes, bias, calendar, and companies. `live.py`, `bias.py`, `econ.py`, `companies.py`, `score.py` do those pieces. `probe.py`, `probe_worker.py`, and `sample_ttwo.py` are source checks. |
| `.github/workflows/` | `update.yml` runs `engine/update_levels.py` on weekdays (11:30, 22:00, 22:30 UTC). `live.yml` runs `engine/refresh_live.py` every 5 minutes. `probe.yml` runs the probe scripts. All three commit results back to `main`. |
| `worker/worker.js` | Cloudflare Worker that fetches Yahoo data for the site (quotes, charts, search, news). Used by `docs/livebar.js` and `docs/research.html`. |
| `grok/` | Grok Bot notes. Rules in `README.md`, entries in `x-notes.md`. |
| `probe/` | Saved probe output from the Probe sources workflow. |
| `requirements.txt` | `yfinance` and `pandas`. |

`README.md` is a short project blurb. `engine/live.py` and `engine/refresh_live.py` still say the live job runs every 30 minutes; the workflow runs it every 5 minutes.

## Current known issues / next up

- **(FIXED 2026-12-23 by Claude) NaN QQQ spot crashed the daily levels job.** `gex.load_yahoo()` does `float(t.history(period="5d")["Close"].iloc[-1])` with no check for a missing or NaN close. `engine/update_levels.py` then calls `build()`, which hits `centre = round(spot / 5) * 5` and raises `ValueError: cannot convert float NaN to integer`. This already failed **Update levels** on 2026-12-22 (manual run) and 2026-12-23 12:03 UTC (scheduled). Next step: reject a bad QQQ spot, keep the previous `docs/data/levels.json`, and exit cleanly.
- After the 2026-12-23 morning failure, `docs/data/levels.json` was still stamped `2026-12-22 18:02` ET. The later weekday runs at 22:00 and 22:30 UTC can still refresh it if Yahoo returns a real close.
- `grok/x-notes.md` has no entries yet.
- **GEX levels audit (2026-12-23):** see the section below. Engine and site code were not changed in that audit.

## GEX Levels Audit — For Claude to Review

Audited 2026-12-23 ~15:25 ET by Grok Bot. Code in `engine/` and `docs/` was not edited. Please double-check the items below together.

**Verdict:** The 2026-12-22 18:02 ET snapshot is internally consistent (QQQ→MNQ conversion, wall ranking, expected-move arithmetic, Black-Scholes gamma/vanna/charm formulas). Those numbers are **not** reliable as “today’s” GEX levels on 2026-12-23. The live site was still showing that snapshot during the 2026-12-23 cash session, with no stale warning. A pre-market run on 2026-12-22 also published junk walls.

### What looks right
- Snapshot conversion: `ratio = mnq_price / qqq_price` (`engine/update_levels.py` line 49). Stored `41.5764` vs `27822.5 / 669.19 = 41.57638`. Every `levels[].mnq` and `gamma_by_strike[].mnq` matches `round(qqq * 27822.5 / 669.19, 2)`.
- Wall ranking from stored `gamma_by_strike` matches the published strikes: Call Walls 670 / 680 / 675 / 700, Put Walls 660 / 665 / 650 / 640, King 680. Put walls correctly sort most-negative put GEX first (`engine/gex.py` lines 157–161, `pick_walls(..., biggest_first=False)`).
- Expected move: `669.19 * 0.157 * sqrt(1/252) * 41.57638 ≈ 275` MNQ points. Matches `expected_move_mnq`.
- Black-Scholes gamma (`engine/gex.py` lines 98–101) matches a numerical delta derivative. Dollar GEX `gamma * OI * 100 * S^2 * 0.01` (lines 103–107) is the usual $ gamma per 1% move. Vanna `-φ(d1)*d2/σ` and charm `-dΔ/dT / 365` (lines 110–118) match numerical checks. Call/put charm agree when `q = 0`.
- Gamma flip is a true spot sweep from 92% to 108% of spot, 80 steps, linear interpolation, closest zero to spot (lines 170–182). Published flip QQQ 668.03 / MNQ 27774.27 sits just below the 669.19 / 27822.50 snapshot, which fits slightly positive net GEX (+0.35B).
- After-close 2026-12-22 chain looks usable: 3072 contracts, ATM IV 15.7% on the 1-day expiry, IV term structure rising after that. QQQ 677.99 → 669.19 (−1.3%) matches MNQ 28184.75 → 27822.50.

### Wrong or questionable, highest impact first

1. **Site is showing yesterday’s levels as if they were current (high).**
   - `docs/data/levels.json` `generated_et`: `2026-12-22 18:02`. GitHub Pages served the same file on 2026-12-23 afternoon.
   - Weekday 11:30 UTC **Update levels** run failed 2026-12-23 12:03 UTC (`ValueError: cannot convert float NaN to integer` in `engine/update_levels.py` `build()`, Actions run 51327426180). Claude’s later NaN guard is on `main`, but the 22:00/22:30 UTC refresh had not landed yet at audit time.
   - Live MNQ was ~28,085 while the page “Price” row and tiles still used 27,822.50. `docs/index.html` lines 189–196 and 221 measure “pts below/above price” and the Price row from `d.mnq_price`, not the live bar. Live bar (`docs/livebar.js` lines 19–21) correctly used ~28,085, so the same page showed Call Wall as +34 pts in the table and Call Wall 3 as 21 pts below live.
   - Stale chip only appears after 30 hours (`docs/index.html` lines 184–185). Age was ~21 hours, so no warning.
   - Independent recompute at ~15:26 ET 2026-12-23 with the current engine: QQQ ~675.72, MNQ ~28082.5, net GEX ~+2.44B, Call Walls 680/700/685/690, Put Walls 675/660/670/650, King 680, G-Flip QQQ ~670.53 / MNQ ~27867, expected move ~±166 pts, ATM IV ~9.4%. Please confirm after the next successful levels job.

2. **Pre-market Yahoo IV junk passed the filter and was published (high).**
   - 2026-12-22 07:03 ET snapshot (`history.json` second entry; git `d761bd2`): QQQ 677.99, MNQ 28184.75, **options_used 1536** (vs 3426 the prior evening), **ATM IV 6.3% on every expiry**, expected move 111, **net GEX 0.00**, Call Walls QQQ **720 / 730 / 725 / 705**, Put Wall 2 QQQ **600**. Those MNQ walls (Call Wall 29931, Put Wall 2 24943) sat far from price all morning.
   - `engine/gex.py` line 57 keeps `0.05 < iv < 3.0`. Flat 6.3% Yahoo IV is above 5%, so the junk chain was accepted. The 11:30 UTC cron is 06:30 ET, before the cash open.
   - `engine/score.py` still scores that window (`docs/data/score.json` start `2026-12-22 07:03`).
   - Please decide: skip the pre-market run, raise/replace the IV sanity check (flat IV across expiries, too few contracts vs prior snapshot), and stop writing bad snapshots into `history.json`.

3. **0DTE time, expiry, and IV floor (high).**
   - `T = max(days, 0.5) / 365.0` (`engine/gex.py` lines 62 and 90). Calendar days, not hours. On expiry afternoon, 0.5 day overstates remaining time; at 15:26 ET on 2026-12-23, hours-to-16:00 T was ~0.000065 vs engine 0.00137.
   - `days < 0` is the only expiry skip (lines 49 and 81). On 2026-12-22 18:02 ET, `iv_by_expiry` still had `days: 0` with IV 5.6%, so expired 0DTE was still in the book after the cash close.
   - IV floor is one-sided near expiry. At audit time, 0DTE ATM call IV was ~3.4% (dropped) and ATM put IV ~5.3% (kept). Raw 0DTE with OI>0: 31 calls vs 3 puts had IV ≤ 5%. Recompute with a 1% floor moved net GEX from ~+2.44B to ~+4.49B and King from 680 to 675.
   - `date.today()` (lines 45 and 73) is the runner’s local date, not `America/New_York`. GitHub is UTC. A run after 19:00 ET would roll `days` a day early. Current crons are before that, but manual/late runs are exposed.
   - Please check: drop expired 0DTE after 16:00 ET, use hours-to-expiry for `T`, use ET dates, and stop dropping only the low-IV side of 0DTE.

4. **Yahoo cash history is missing 2026-12-22 (high / data quality).**
   - At audit time, `QQQ` and `^NDX` daily history had 2026-12-21 then 2026-12-23, with **no 2026-12-22 bar**. `MNQ=F` did have 2026-12-22. `gex.load_yahoo()` uses `history(period="5d")["Close"]` (lines 40–44). A missing session can produce NaN (the 2026-12-23 crash), a stale prior close, or a live incomplete bar. Spot is the daily close/last, while `get_mnq()` uses 1-minute MNQ (`engine/update_levels.py` lines 20–43). Please confirm Yahoo still has a hole for 2026-12-22 and whether spot should come from a quote, not the daily bar.

5. **QQQ→MNQ scaling caveats (medium).**
   - Method is a single contemporaneous ratio, no separate dividend/carry model. That is reasonable if both prices are from the same moment. Snapshot MNQ source is the 15:59 ET candle; QQQ is Yahoo daily Close. MNQ daily close on 2026-12-22 was 27814.50 vs 27822.50 used. Small, but not the same print.
   - `live.json` does not store QQQ or the ratio. During 2026-12-23 the live MNQ/QQQ ratio was ~41.565 vs snapshot 41.5764. Levels were not rescaled as futures moved.
   - Please check whether Keyaan should treat MNQ levels as frozen until the next successful daily job.

6. **Heatmap buckets and sign labels (medium).**
   - `engine/update_levels.py` line 73: `"1d"` bucket is `days 0..1`, so 0DTE and 1DTE are merged. `"3d"` is exactly 3. Snapshot 3d column is all zeros because 2026-12-25 is Christmas; the site still draws a full empty column (`docs/index.html` lines 250–263).
   - Heatmap values are **net** GEX, but the legend says Puts / Calls (`docs/index.html` line 99). Example: 670 / 2d is −62.6 (purple) even though that strike is the Call Wall.
   - `docs/surfaces.html` lines 188–216 call the most positive net cell “biggest call bet” and the most negative “biggest put bet”. RIGHT NOW said hill QQQ 695 / MNQ 28896 and valley QQQ 650, while the footnote under it said hill MNQ 27856 and valley 27440 (the Call Wall / Put Wall). Please reconcile.

7. **Frontend display bugs (medium).**
   - `$2` buckets use `Math.floor(strike/2)*2` (`docs/index.html` lines 200–203). Live page tagged Call Wall 3 (QQQ 675) on the **674** row and Put Wall 2 (QQQ 665) on the **664** row. Price QQQ 669.19 and G-Flip 668.03 share the 668 row.
   - Chip text says “3,072 option contracts used” (`docs/index.html` line 187). `options_used` is the count of option rows, not open-interest contracts.
   - IV chip says “Live from options” (`docs/index.html` line 278) on delayed/snapshot IV. Desktop showed a **today 5.6%** bar from the expired 0DTE chain.
   - Mobile IV filter is a hardcoded day list `[0,1,3,7,10,18,32,39]` (`docs/index.html` line 267). At 390px width the chart showed only today / 1d / 7d.
   - `parseET` builds a local `Date` then applies a fixed 300-minute ET offset (lines 173–185). Fine in EST, wrong in EDT.
   - Key levels table otherwise prints the JSON MNQ/QQQ numbers, signs, and experimental tags correctly. Paste line matches `levels.json`.

8. **Smaller model caveats (lower, still worth a look).**
   - `RATE = 0.04` and no dividend yield (`engine/gex.py` lines 21, 98–118). 10-year yield was >5% on 2026-12-23 headlines. Gamma is not very sensitive to `r`, but this is a rough constant.
   - Call walls rank **call GEX only**, put walls **put GEX only**, King ranks **absolute net** (lines 157–162). Call Wall 670 had call 780.0 / put −602.4; King 680 had the larger net.
   - Dealer assumption is long calls, short puts (comment on lines 104–105). Standard naive GEX, not observed dealer inventory.
   - Charm and VEX remain experimental (lines 165–168). Published VEX is QQQ 625 / MNQ 25985, ~6.6% below spot.
   - Expected move skips `days == 0` (lines 132–140) and uses `sqrt(1/252)` while `T` uses `/365`.
   - Yahoo OI is typically prior-day; quotes/IV are delayed. Fine as a free daily model, not an intraday GEX feed.
   - First `history.json` row was backfilled to `generated_et` `2026-12-21 16:00` (`engine/update_levels.py` lines 158–159) even though that snapshot was generated 18:30 ET.

### Please double-check
1. After the next successful `update_levels.py` run, do published walls match a fresh `gex.load_yahoo()` + `gex.levels()` recompute?
2. Should the 06:30 ET job be disabled or gated until cash-session IV/OI look sane?
3. Should expired 0DTE be dropped after 16:00 ET, and should `T` use hours?
4. Is the missing QQQ 2026-12-22 daily bar still present on Yahoo, and did that cause the NaN crash?
5. Should the page refuse to present 20-hour-old levels without a stale warning, and should “Price” / distance tiles use live MNQ?
6. Should the bad 2026-12-22 07:03 history window be excluded from the scorecard?

## Handoff Log

Newest first. Copy this shape for each new entry:

```
### YYYY-MM-DD — Agent name
- Changed:
- Files:
- Still open:
```

### 2026-12-23 — Grok Bot (GEX audit)
- Changed: Added **GEX Levels Audit — For Claude to Review**. No engine or site code changes.
- Files: `HANDOFF.md`
- Still open: Claude to review the audit items, especially stale 2026-12-22 levels on the live site, the 2026-12-22 07:03 junk snapshot, 0DTE `T`/IV-floor handling, and the missing Yahoo QQQ 2026-12-22 daily bar.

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
