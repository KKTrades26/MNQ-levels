# GEX backtest: Formula A5 (for Claude to verify and re-run)

Grok Bot added this folder so Claude can check and re-run the winning GEX formula backtest before anything changes on the live site. **Nothing on the live site changes in this PR.** No `engine/` or `docs/` files are touched. Keyaan approves any live formula change himself.

## Winning formula: Formula A5 (`UnifiedCent50_Flip30_Exp14_Vanna2_K15_Vex7_MNQ`), QQQ-only

Keyaan's rule: deploy **only what was actually backtested**. The backtest used **QQQ chains only**, so the live website should use QQQ only, with **no untested `^NDX` blend**. (The report mentions `^NDX` as a possible live add-on; that was never backtested, so it is out.)

- **DTE and weighting:** `1–14 DTE` after close (`0–14 DTE` intraday), pure Open Interest (`oi`), exponential near-term decay `exp(-DTE / 14)` on Walls, King, Charm, and VEX.
- **Dealer flow (Walls and King):** `Net_GEX + 2.0 * VEX`.
- **Dynamic ranges:** Walls `±2.0 * EM`, King `±1.5 * EM` (max `|Net_GEX + 2*VEX|`), Charm and VEX `±1.0 * EM` (Charm uses a 2-day `T` floor; VEX uses `1–7 DTE`).
- **Unified flow-weighted 50-pt bin centroid:** put strikes into `50-pt` MNQ bins and pick the winning cluster bin, then snap to the flow-weighted strike centroid `sum(K_mnq * w) / sum(w)` inside that bin. Used for CW1, PW1, King, Charm, and VEX (removes the ±25-pt rounding error of bin midpoints).
- **Gamma Flip:** unweighted `1–30 DTE` options, spot sweep of `±15%` (151 grid points, strikes over `±30%`), linear zero-crossing closest to spot.
- **Expected Move and conversion:** `S * ATM_IV / sqrt(252)` from the front expiry (`DTE >= 1`), mapped to MNQ with the exact `MNQ / QQQ` spot ratio.

### Config in code
In `wave6_oos_duel.json`, Formula A5 is the entry **`W6_A_unified_cent`**. Its config is the A5 config in `formulas_registry.json` under `formulas.A5.config`:

```python
FORMULA_A4_CFG = dict(FORMULA_A3_CFG, centroid_mode="bin_centroid", flip_max_dte=30, flip_unweighted=True)
FORMULA_A5_CFG = dict(FORMULA_A4_CFG, aux_centroid=True)
```

Note: `formulas_registry.json` still lists `"active_benchmark": "A3"` (the previous champion A5 was compared against). A5 is marked `"status": "ultimate_undefeated_champion"`.

## 7-year verified stats (2019–2025)
1,719 clean MNQ/NQ sessions, 11,482,076 QQQ option rows, 500 matched-distance permutations. Every level `p < 0.05`.

- **All Walls (25-pt):** 60.2% (798/1325, +3.94 pp vs random, p=0.002, +27.7 pts avg bounce), vs current Repo 57.7% (+14.5 pts). **10-pt:** 54.7% (637/1164, +3.12 pp, p=0.004).
- **CW1 / PW1 (25-pt):** 58.5% (p=0.002) / 62.0% (p=0.046).
- **King Pin (±0.5%):** 28.5% (+4.22 pp, p=0.002; 32.5% in unseen 2025, p=0.036).
- **Charm / VEX (25-pt):** 58.7% (p=0.032) / 60.5% (p=0.012).
- **Gamma Flip (-G/+G):** 1.604x (+108 pts, t=17.00; +226 pts in unseen 2025).
- **Expected Move:** 73.3% close inside.
- **Unseen 2025 blind OOS (234 sessions):** 59.2% (25-pt walls, 100/169) and 57.4% (10-pt walls). Beat or matched A3 in 7/7 years (2019–2025).

Full tables, year-by-year results, and rejected ideas: `ultimate_multiyear_report.md`.

## Files in this folder
| File | What it is |
| --- | --- |
| `ultimate_multiyear_report.md` | Full 7-year report and plain-English A5 spec. |
| `formulas_registry.json` | Formula lineage registry (Repo -> A1..A5) with configs and stats. |
| `multiyear_engine.py` | 7-year backtest engine (loads data, computes levels, metrics). |
| `wave2_engine.py` | Helpers imported by `multiyear_engine.py`. |
| `wave3_engine.py` | Helpers imported by `multiyear_engine.py`. |
| `run_wave6_oos_duel.py` | Final Wave 6 duel that produced A5. |
| `wave6_oos_duel.json` | Raw output of that duel (A5 = `W6_A_unified_cent`). |

No data files are included (the Parquet data is about 480 MB). Download it as below. Needs Python 3 with `numpy`, `pandas`, `pyarrow`, `scipy`.

## Free data source and how to reproduce (no paid APIs)
1. **Historical QQQ options chains (2019–2025, 4:00 PM ET snapshots with OI, IV, Greeks):** free public GitHub repo https://github.com/anahatsingh-ui/options-dataset-hist. Download `qqq_options_2019.parquet` through `qqq_options_2025.parquet` plus `qqq_underlying.parquet` into a `data/` folder.
2. **Historical `MNQ=F` and `NQ=F` daily OHLC (2018–2025):** free Yahoo Finance v8 chart API JSON, saved as `mnq_f_2018_2025.json` and `nq_f_2018_2025.json` in `data/`. `NQ=F` fills Jan–May 2019, before MNQ launched. 29 quarterly continuous-contract roll seams are excluded by the `ratio_jump` filter, leaving 1,719 clean sessions.
3. **Split:** 2019–2023 Train | 2024 Validation | 2025 Blind Holdout OOS.

**How to run:** `python3 run_wave6_oos_duel.py --data-dir /path/to/data` (or set `MNQ_DATA_DIR`; without either, the scripts look for `./data`). Add `--only-2025` to print just the 2025 block.

The scripts are portable now. There are no hard-coded `/workspace/...` paths. The data folder is picked in this order: `--data-dir`, then `$MNQ_DATA_DIR`, then `./data` in the current folder, then `data/` next to the script. Results are written to `wave6_oos_duel_rerun.json` next to the script (change with `--out`), so the saved `wave6_oos_duel.json` is never overwritten.

```bash
pip install numpy pandas pyarrow scipy
cd grok/gex-backtest
python3 run_wave6_oos_duel.py --data-dir /path/to/data
```

Full spot-check (look-ahead, sensitivity, baseline CIs, proximity, data check): `python3 verify_a5.py --data-dir /path/to/data --yahoo-dir yahoo`. See `CLAUDE_SPOT_CHECK_RESPONSE.md`.

Compare the printed numbers for `W6_A_unified_cent` with the stats above and with the saved `wave6_oos_duel.json`.
