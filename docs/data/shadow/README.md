# Formula A5 shadow test (pre-registered)

This folder is a **forward paper test**. The live site does not read these files. Live GEX levels stay on Formula / `engine/gex.py`. Nothing here changes `docs/data/levels.json`.

## What is logged

Each successful levels-job run writes:

- `levels_a5.json` — latest snapshot (Live walls and A5 walls from the **same** QQQ chain and the **same** spot prices)
- `score_log.jsonl` — append-only log of snapshots and later scores

Each snapshot stores UTC and ET timestamps, run type (`5pm` / `morning` / `other` from the ET hour), QQQ and MNQ spots, `live_version`, `a5_version`, `contract_count`, `iv_filtered_count`, and a **SHA-256 content hash** of `engine/formula_a5.py` and `engine/shadow_a5.py` (`sha256:...`). The hash is of file contents, not a git commit, so a shallow GitHub Actions clone cannot make it change on every bot data commit.

## Duration

**60 scored trading days** (~3 months). Only the **5 PM ET family** snapshot counts (one independent scored day). Morning runs are logged with `eligible_for_scoring: false` and are never included in the 60-day score.

The levels job is scheduled twice in the evening window (5:00 and 5:30 PM ET in winter; 6:00 and 6:30 PM ET in summer). **The first 5pm snapshot logged for that date is the one that counts for scoring.** A second run in the same window only overwrites `levels_a5.json` and does not append another scored snapshot.

Weekends, NYSE full-close holidays, and contract-roll days are skipped. Roll days use the same filter as `grok/gex-backtest/`: `|next_ratio / ratio − 1| > 1%`. The next session is the next trading day after the snapshot date.

Scoring uses the MNQ=F 1-minute bars the levels job already fetches for the MNQ print. No extra network calls.

## Hit rule and scoring window

The **hit rule** matches the backtest. Wall 1 on each side (Call Wall 1 / Put Wall 1):

- **Touched** if the next session’s high/low comes within **25 points** of the wall
- **Held** if the session close finishes back on the right side (close ≤ Call Wall, close ≥ Put Wall)

The **10-pt** touch/hold score is recorded as a secondary check. King hit / distance (`±0.5%` of spot, same as the backtest) is secondary metadata and is **not** part of the pass rule.

The **scoring window is the 9:30–16:00 ET cash session**, not Yahoo’s full-Globex daily bar. Cash hours are the window used for the locked pass rule, because that is when the walls are most defended. Each scored record also stores **full-day OHLC** from the same already-fetched bars, plus full-day hit/hold metadata, so the result can be sanity-checked both ways. Full-day numbers are not part of the pass rule.

## Pass rule (locked)

After 60 scored days, Formula A5 passes **only if both** are true:

1. A5 beats Live on **All Walls 25-pt** hit rate with a **paired day sign-flip permutation test at `p < 0.05`**
2. The gap (A5 minus Live) is **positive on the 10-pt score** too

Both checks use the cash-session scores.

## Decision rule

- **If it passes:** propose the live change to Keyaan. A live formula change still requires Keyaan’s explicit approval.
- **If it does not pass:** A5 stays out and Live remains unchanged.

## No peeking / no mid-test edits

Do not tune or modify A5 during the 60-day window. The report flags it if the A5 content hash changes mid-test. Any new formula candidate gets its own separate shadow file and its own fresh 60-day clock.

On-demand report (does not update any webpage):

```bash
python3 scripts/shadow_report.py
```

The report prints days scored out of 60, a `days_missed` coverage counter, cash-session hit rates, the paired sign-flip p-value, and the content-hash check.
