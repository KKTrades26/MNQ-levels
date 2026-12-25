# Claude spot-check response: GEX Formula A5 (PR #5)

Prepared by Grok Bot, 2026-12-24. Nothing on the live site is changed. All numbers come from `verify_a5.py`, and its output is saved in `verify_a5_results.json`.

**How to run:** `python3 verify_a5.py --data-dir /path/to/data --yahoo-dir yahoo`
Wave 6 rerun: `python3 run_wave6_oos_duel.py --data-dir /path/to/data`

## Bottom line
- **Look-ahead: none found in the date alignment.** Levels for day T use the option chain dated T. Price and IV in that chain are the T end-of-day snapshot. The levels are scored on the **next** session, T+1.
- **2025 was not a clean blind year.** The first study tuned on 2025 H1. Later, 2025 was scored in 6 separate finalist duels, and one candidate was rejected *because* it failed 2025.
- **About 400 candidate formulas were tried**, not ~220.
- **A5 vs the live repo formula, All Walls 25-pt:** 60.2% vs 57.7%, a gap of +2.54 pp. The paired day-cluster p-value is 0.040 before correction. After a Bonferroni correction for the formulas tried, it is about 1.0. So the edge over the live formula is **not statistically established**.
- **A5 walls are identical to A4 walls** (798/1325 for both). A5 only changes King, Charm and VEX, by applying the centroid to them.
- **Sensitivity:** decay and VEX weight are flat. The 50-pt bin is a mild peak: 37.5 pt gives 58.9% and 62.5 pt gives 58.8%.
- **Verdict:** A5 does not hold up as a proven improvement over the live formula. It is directionally better, with a bigger average bounce (+27.7 vs +14.5 pts) and a better King (28.5% vs 20.7%). But the wall hit-rate gain is small and does not survive multiple-testing correction. No simpler formula tested here beats A5 on walls. A3 is 58.9%, and its gap to the repo is not significant (p=0.35).

## 1–2. Files and portable paths
- The PR #5 files (`grok/gex-backtest/` on `cursor/gex-formula-a5-backtest-5945`) are byte-identical to `/workspace/quant-backtest/`.
- `multiyear_engine.py`, `wave2_engine.py` and `run_wave6_oos_duel.py` no longer contain `/workspace/...` paths. They take `--data-dir`, fall back to `$MNQ_DATA_DIR`, then `./data`.
- `multiyear_engine.py` also gained an optional `chain_shift` argument, used only for the look-ahead diagnostics.
- The runner writes `wave6_oos_duel_rerun.json` and has a `--only-2025` flag.
- I copied the scripts to another folder and ran them with only `MNQ_DATA_DIR` set. They worked.

## 3. Look-ahead check (most important)
**Code path.** `load_7yr_mnq_data` sets `next_* = shift(-1)`. `compute_levels_series` takes the chain with `by_date.get(dates[i])`, which is the chain dated T. `fast_metrics` and `full_eval_v4` score against `next_high/low/close_mnq`, which is session T+1.

**Is the chain dated T really the end of day T?** I estimated the underlying price from put-call parity on near-ATM options, over 1,745 days:
- Median absolute error against the QQQ close of **T: 0.14%**.
- Against T-1: 0.76%. Against T+1: 0.83%.
- The T close is the closest match on 78.9% of days.
- So the prices and IV are the T end-of-day snapshot.

**Open interest timing.** |OI(T+1) − OI(T)| correlates 0.65 with volume on T, while |OI(T) − OI(T−1)| correlates only 0.23. So the OI stamped on date T is the OI as of the **T−1** close, which OCC publishes on the morning of T. It is one day stale, but it was known before T+1, so it is not look-ahead.

**Scored session.** The gap from row T to the scored session is 1 day on 1,355 rows, 3 days on 301 rows (weekends), and 2 or 4 days on 63 rows (holidays). It is never 0.

### Three worked examples
| Row T (chain date) | Option quote date in chain | QQQ close T / MNQ close T | A5 CW1 / PW1 / King / Flip (MNQ) | Scored MNQ session | Scored O/H/L/C | A5 wall result |
|---|---|---|---|---|---|---|
| 2023-06-14 | 2023-06-14 (7,088 rows) | 365.90 / 15012.75 | 15386.12 / 14893.76 / 14986.13 / 14719.49 | **2023-06-15** | 15041.00 / 15252.00 / 14883.00 / 15188.00 | PW1 touched (low 14883 ≤ 14893.76+25), held (close 15188 ≥ PW1), bounce +294 |
| 2024-03-13 | 2024-03-13 (8,682 rows) | 440.25 / 18078.50 | 18264.25 / 17802.30 / 18261.29 / 17991.46 | **2024-03-14** | 18093.00 / 18178.25 / 17915.25 / 18024.50 | no wall touched |
| 2025-04-07 | 2025-04-07 (9,270 rows) | 423.69 / 17563.25 | 19063.15 / 16995.76 / 17615.50 / 18705.08 | **2025-04-08** | 17650.25 / 18357.25 / 16972.00 / 17243.75 | PW1 touched (low 16972), held, bounce +248 |

Raw rows for 2023-06-14:
- 2023-06-15 366C: OI 1940, IV 0.2588, mark 1.94
- 2023-06-15 366P: OI 757, IV 0.2002, mark 1.52
- 2023-06-16 375C: OI 43679
- 2023-06-16 240P: OI 321613

Raw rows for 2024-03-13:
- 2024-03-14 440C: OI 1349, mark 2.15
- 2024-03-14 440P: OI 2189, mark 1.52
- 2024-03-15 445C: OI 44539
- 2024-03-15 344.78P: OI 95786

Raw rows for 2025-04-07:
- 2025-04-08 424C: OI 313, IV 1.01, mark 8.81
- 2025-04-08 424P: OI 458, IV 0.649, mark 5.90
- 2025-04-17 490C: OI 63615
- 2025-04-17 370P: OI 140312

The full raw rows are in `verify_a5_results.json` under `lookahead.examples`.

### Deliberately leaky alignments, for comparison (All Walls 25-pt, clean sessions)
| Alignment | A5 | Repo |
|---|---:|---:|
| **Correct: chain T, scored on T+1** | **60.23% (798/1325)** | **57.69% (788/1366)** |
| Leak: chain T scored on the same day T | 97.9% | 100.0% |
| Leak: chain T+1 scored on session T+1 | 57.1% | 58.4% |
| Stale: chain T−1 scored on T+1 | 59.0% | 56.7% |

The same-day leak gives about 98–100%. The reported 60% is nowhere near that, which fits the correct alignment.

**Minor caveat.** The roll-seam filter `|next_ratio/ratio − 1| > 1%` uses the T+1 close, so it looks one day ahead, but only to drop rows. If the session after each seam is also dropped, A5 is 60.05% and Repo is 57.62%. The effect is negligible.

**Verdict: no look-ahead bias.** A strict rerun gives the same numbers as the PR.

## 4. Was 2025 blind? Trial count and multiple testing
Timeline from the saved files, all dated 2026-12-23:
1. **2025-only study** (`backtest_report.md`, `r1_r2/r3/r4/results.json`): tuned on **2025 H1** and tested on 2025 H2. So 2025 was seen from the very start.
2. **3-year MNQ rounds:** IS was 2023–24. The 2025 OOS was opened in round 5.
3. **Waves 2 and 3:** screens ran on IS 2023–24. The 2025 duels were wave2d and wave3.
4. **Waves 4, 5 and 6:** screens ran on 2019–24. The 2025 duels were wave4, wave5 and wave6.

**2025 was used for selection.** `ultimate_multiyear_report.md` says the Wave 4 candidate was "rejected immediately" because it failed 2025. Wave 2 rejected Tri3 on 2025. So the claim that 2025 was "touched ONLY for frozen finalist duels" is not strictly true: 2025 results fed back into which formulas survived.

**A5's own parameters were not changed after 2025.** A5 = A4 + `aux_centroid`, and A4's walls equal A5's walls. No file shows A5 being retuned after wave 6.

**Trial count** (`count_trials.py`, `trial_inventory.json`), counting distinct named candidates per stage and including benchmarks:
- 2025-only study: 46
- 3-year rounds: 27
- Wave 2: 62
- Wave 3: 97
- Wave 4a: 101
- Wave 4b: 28
- Wave 5a: 25
- Wave 6a: 21

That is **about 407 stage entries**. The union of distinct names is 379. Either way it is well above the "~220+" in the report. Duel finalists are mostly repeats of earlier candidates.

**Multiple-testing correction, A5 vs live repo, All Walls 25-pt, 2019–2025:**
- Uncorrected paired p = 0.040 (day sign-flip permutation) or 0.044 (day-cluster bootstrap).
- Bonferroni with N = 220: p ≈ 1.0. With N = 407: p ≈ 1.0. Even with only N = 10 it would be 0.40.
- The p = 0.002 quoted in the PR is A5 **vs a matched-distance random level**, not vs the live formula. It does not answer whether A5 beats the repo, and it is not corrected for selection.

## 5. ±25% sensitivity of A5
| Variant | All Walls 25-pt (2019–25) | Avg bounce | King ±0.5% | Flip ratio | 2025 walls |
|---|---:|---:|---:|---:|---:|
| **A5 base** | **60.23% (798/1325)** | +27.7 | 28.5% | 1.604 | 59.17% |
| decay 10.5d | 59.63% (802/1345) | +26.7 | 28.2% | 1.604 | 57.89% |
| decay 17.5d | 60.06% (788/1312) | +27.4 | 28.7% | 1.604 | 59.04% |
| VEX weight 1.5x | 59.85% (793/1325) | +27.7 | 28.3% | 1.604 | 58.93% |
| VEX weight 2.5x | 60.14% (798/1327) | +27.7 | 28.3% | 1.604 | 59.28% |
| King range 1.125 EM | 60.23% | +27.7 | 30.1% | 1.604 | 59.17% |
| King range 1.875 EM | 60.23% | +27.7 | 27.2% | 1.604 | 59.17% |
| bin 37.5 pt | 58.88% (786/1335) | +24.4 | 28.7% | 1.604 | 59.15% |
| bin 62.5 pt | 58.77% (767/1305) | +23.7 | 28.5% | 1.604 | 57.06% |

- Decay and VEX weight sit on a flat plateau.
- The King range only affects King. A narrower 1.125 EM range actually gives a higher King rate (30.1%).
- The 50-pt bin is a mild peak, about 1.3–1.5 pp above both neighbours, and the bounce drops by about 3–4 pts on either side. That is a mild sign of tuning, not a sharp overfit spike.

## 6. Fair baseline and 95% confidence intervals
Both formulas use the same clean sessions, the same hit rule (touch within 25 or 10 pts, held if the close is back on the right side), and CW1+PW1 only. Touch counts differ because the formulas place walls differently.

| Period | A5 walls | 95% CI (Wilson) | Repo walls | 95% CI (Wilson) | Diff | Day-bootstrap 95% CI of diff | Paired p (day perm) |
|---|---|---|---|---|---|---|---|
| 2019–25, 25-pt | 60.23% (798/1325) | 57.6–62.8 | 57.69% (788/1366) | 55.0–60.3 | +2.54 pp | +0.02 to +4.98 | 0.040 |
| 2019–25, 10-pt | 54.73% (637/1164) | 51.9–57.6 | 52.74% (645/1223) | 49.9–55.5 | +1.99 pp | −0.66 to +4.66 | 0.150 |
| 2019–24, 25-pt | 60.38% (698/1156) | 57.5–63.2 | 58.30% (699/1199) | 55.5–61.1 | +2.08 pp | −0.49 to +4.69 | 0.117 |
| 2025, 25-pt | 59.17% (100/169) | 51.6–66.3 | 53.29% (89/167) | 45.7–60.7 | +5.88 pp | −0.62 to +12.58 | 0.089 |
| 2025, 10-pt | 57.41% (93/162) | 49.7–64.8 | 50.63% (80/158) | 42.9–58.3 | +6.77 pp | −0.39 to +13.82 | 0.060 |

Other comparisons, 25-pt:
- A5 vs A3, 2019–25: +1.31 pp, p = 0.020.
- A3 vs Repo, 2019–25: +1.23 pp, p = 0.35.
- A5 vs A3, 2025: +0.11 pp, p = 0.95.

Other levels, 2019–25:
- King: A5 28.5% (Wilson 26.4–30.7) vs Repo 20.7% (18.9–22.7). The CIs do not overlap.
- Flip ratio: 1.604 vs 1.582.
- Average wall bounce: +27.7 vs +14.5 pts.

The unpaired two-proportion z-test gives p = 0.18 for the full-period 25-pt gap. The paired day test is the fairer one and gives 0.040.

## 7. 2025-only rerun with the portable script
Command: `python3 run_wave6_oos_duel.py --data-dir /workspace/quant-backtest/data --only-2025`

For `W6_A_unified_cent` (A5) in 2025:
- 25-pt walls: 59.17% (100/169), bounce +25.8, p = 0.192
- 10-pt walls: 57.41% (93/162)
- King: 32.5%

The rerun JSON is **identical to the saved `wave6_oos_duel.json`**, with 0 differing values across all 4 configs and all blocks. It matches the PR report exactly.

## 8. Keyaan's trading zone (distance from the prior close, T)
| Level | A5 within ±100 | A5 within ±200 | Repo within ±100 | Repo within ±200 |
|---|---:|---:|---:|---:|
| CW1 | 27.3% | 56.5% | 33.7% | 65.4% |
| PW1 | 23.9% | 57.0% | 24.4% | 49.5% |
| Any wall (CW1 or PW1) | 44.4% | 81.4% | 53.6% | 84.3% |
| King | 49.2% | 80.4% | 39.0% | 63.9% |
| Flip | 32.9% | 60.2% | 45.4% | 72.0% |

Distances from the T+1 open are almost the same.

Touched walls within ±100 of the prior close, 2019–25:
- A5: 60.5% held (n = 666), bounce +22.9
- Repo: 56.7% held (n = 795), bounce +8.4

Touched walls within ±200:
- A5: 62.4% (n = 1068), bounce +30.3
- Repo: 58.2% (n = 1175), bounce +15.9

In 2025 only, touched walls within ±100:
- A5: 54.0% (n = 50), bounce −19.4
- Repo: 41.4% (n = 70), bounce −79.8

In 2025 only, touched walls within ±200:
- A5: 61.0% (n = 105), bounce +5.8
- Repo: 52.7% (n = 129), bounce −23.9

The repo puts a wall near price more often. When an A5 wall is near price and gets touched, it holds more often and bounces more.

## 9. Data mirror spot-check
`anahatsingh-ui/options-dataset-hist` is an **unverified public mirror**.

Second-source check against fresh Yahoo Finance daily data:
- **QQQ close:** the mirror matches Yahoo on all 1,749 overlapping days from 2019 to 2025. The maximum difference is 0.00003.
- **MNQ=F close:** the stored file matches a fresh Yahoo download on all 1,679 days, with a maximum difference of 0.

| Date | Mirror QQQ close | Yahoo QQQ close | MNQ close | Front ATM IV | Top call OI strikes (1–14 DTE) | Top put OI strikes |
|---|---:|---:|---:|---:|---|---|
| 2023-06-14 | 365.90 | 365.90 | 15012.75 | 23.0% | 315, 320, 300 | 240, 300, 290 |
| 2024-03-13 | 440.25 | 440.25 | 18078.50 | 20.0% | 445, 440, 399.78 | 420, 344.78, 400 |
| 2025-04-07 | 423.69 | 423.69 | 17563.25 | 82.9% (tariff crash) | 490, 500, 480 | 370, 410, 385 |

Sanity checks on the chains:
- The strike grid near spot is in $1 steps.
- Bid/ask spreads at the money are tight, for example 2.14/2.16.
- 5–6% of rows have a zero bid or a crossed quote, which is normal for far strikes.
- Some strikes are fractional (344.78, 399.78). These look like adjusted contracts.

**Limit:** I found no free independent historical source for option OI, IV or strikes, so the option-level fields are checked for internal sanity only. The site's `docs/data/history.json` only starts on 2026-12-21, so it cannot be compared with 2019–2025.

## Files
- `multiyear_engine.py`, `wave2_engine.py`, `wave3_engine.py`, `run_wave6_oos_duel.py`: portable scripts
- `README.md`: updated with the one-line run command
- `verify_a5.py`: all spot checks
- `verify_a5_results.json`: raw results
- `count_trials.py`, `trial_inventory.json`: trial counting
- `wave6_oos_duel_rerun.json`: rerun output
- `yahoo/`: fresh Yahoo QQQ and MNQ downloads used for the mirror check
- `formulas_registry.json`, `wave6_oos_duel.json`, `ultimate_multiyear_report.md`: unchanged copies from PR #5
