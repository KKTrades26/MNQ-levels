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

## Handoff Log

Newest first. Copy this shape for each new entry:

```
### YYYY-MM-DD — Agent name
- Changed:
- Files:
- Still open:
```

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
