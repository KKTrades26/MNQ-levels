"""Wave 6 duel (produced Formula A5 = W6_A_unified_cent). Portable version.

How to run:
    python3 run_wave6_oos_duel.py --data-dir /path/to/data
"""
import argparse
import json
import os

from multiyear_engine import load_7yr_mnq_data, FORMULA_A3_CFG, compute_levels_series, fast_metrics, full_eval_v4, resolve_data_dir

HERE = os.path.dirname(os.path.abspath(__file__))

ap = argparse.ArgumentParser(description="Wave 6 duel: A4 vs A5 and variants")
ap.add_argument("--data-dir", default=None, help="folder with qqq_options_YYYY.parquet, qqq_underlying.parquet, mnq_f_2018_2025.json, nq_f_2018_2025.json (default: $MNQ_DATA_DIR, ./data, or ./data next to this script)")
ap.add_argument("--out", default=os.path.join(HERE, "wave6_oos_duel_rerun.json"), help="where to write the JSON results")
ap.add_argument("--only-2025", action="store_true", help="print/verify only the 2025 blind-year block (all years are still computed)")
args = ap.parse_args()

df, by_date, total_rows = load_7yr_mnq_data(years=(2019, 2020, 2021, 2022, 2023, 2024, 2025), data_dir=resolve_data_dir(args.data_dir))
clean = df[~df["is_roll_seam"]].reset_index(drop=True)
df_is = clean[clean["year"] <= 2024].reset_index(drop=True)
df_25 = clean[clean["year"] == 2025].reset_index(drop=True)
print(f"option rows loaded: {total_rows:,} | clean sessions: {len(clean)} | 2025 sessions: {len(df_25)}")

FORMULA_A4_CFG = dict(FORMULA_A3_CFG, centroid_mode="bin_centroid", flip_max_dte=30, flip_unweighted=True)
def a4_with(**kw):
    c = dict(FORMULA_A4_CFG)
    c.update(kw)
    return c

duel = {
    "A4_incumbent": a4_with(),
    "W6_A_unified_cent": a4_with(aux_centroid=True),
    "W6_B_unified_cent_vexLV_ch7": a4_with(aux_centroid=True, vex_lvl_logvol=True, charm_max_dte=7),
    "W6_C_pow2_unified_cent": a4_with(aux_centroid=True, centroid_power=2.0),
}

results = {}
for name, cfg in duel.items():
    lvls_all = compute_levels_series(clean, by_date, cfg)
    m_is = (clean["year"] <= 2024).to_numpy()
    m_25 = (clean["year"] == 2025).to_numpy()
    sl = lambda m: {k: v[m] for k, v in lvls_all.items()}

    ev_is_25 = full_eval_v4(df_is, by_date, cfg, touch_pts=25.0, seed=42, lvls=sl(m_is))
    ev_25_25 = full_eval_v4(df_25, by_date, cfg, touch_pts=25.0, seed=42, include_trader_stats=True, lvls=sl(m_25))
    ev_25_10 = full_eval_v4(df_25, by_date, cfg, touch_pts=10.0, seed=42, lvls=sl(m_25))
    ev_full_25 = full_eval_v4(clean, by_date, cfg, touch_pts=25.0, seed=42, include_trader_stats=True, lvls=lvls_all)
    ev_full_10 = full_eval_v4(clean, by_date, cfg, touch_pts=10.0, seed=42, lvls=lvls_all)

    yby = {}
    for yr in range(2019, 2026):
        my = (clean["year"] == yr).to_numpy()
        yby[str(yr)] = fast_metrics(clean[my].reset_index(drop=True), sl(my), touch_pts=25.0)

    results[name] = {
        "cfg": cfg,
        "is_25": ev_is_25, "oos25_25": ev_25_25, "oos25_10": ev_25_10,
        "full_25": ev_full_25, "full_10": ev_full_10, "yby": yby,
    }

    print(f"\n=== {name} ===")
    blocks = [("OOS 2025", ev_25_25)] if args.only_2025 else [("IS 19-24", ev_is_25), ("OOS 2025", ev_25_25), ("FULL 7YR", ev_full_25)]
    for lbl, ev in blocks:
        w, cw, pw, k, ch, vx, fl = ev["walls"], ev["cw1"], ev["pw1"], ev["king"], ev["charm"], ev["vex"], ev["flip"]
        print(f"  {lbl:8s} (25pt): Walls={w['rate']*100:.2f}%({w['held']}/{w['n']},+{w['edge_pp']:.2f}pp,p={w['p']:.3f},bnc={w['bounce_pts']:+.1f}) | CW1={cw['rate']*100:.1f}%(p={cw['p']:.3f}) | PW1={pw['rate']*100:.1f}%(p={pw['p']:.3f})")
        print(f"                   King={k['rate']*100:.1f}%(+{k['edge_pp']:.2f}pp,p={k['p']:.3f}) | Charm={ch['rate']*100:.1f}%(+{ch['edge_pp']:.2f}pp,p={ch['p']:.3f},bnc={ch['bounce_pts']:+.1f}) | VEX={vx['rate']*100:.1f}%(+{vx['edge_pp']:.2f}pp,p={vx['p']:.3f},bnc={vx['bounce_pts']:+.1f}) | Flip={fl['ratio_pct']:.3f}x(t={fl['t_stat']:.2f})")
    print(f"  OOS 2025 (10pt): Walls={ev_25_10['walls']['rate']*100:.2f}% ({ev_25_10['walls']['held']}/{ev_25_10['walls']['n']}, +{ev_25_10['walls']['edge_pp']:.2f}pp, p={ev_25_10['walls']['p']:.3f})" + ("" if args.only_2025 else f" | FULL 7YR (10pt): {ev_full_10['walls']['rate']*100:.2f}% (+{ev_full_10['walls']['edge_pp']:.2f}pp, p={ev_full_10['walls']['p']:.3f})"))
    if not args.only_2025:
        print("  YBY Walls% 25pt: " + " | ".join(f"{yr}:{yby[str(yr)]['walls_rate']*100:.1f}%" for yr in range(2019, 2026)))

with open(args.out, "w") as f:
    json.dump(results, f, indent=2)
print(f"\nwrote {args.out}")
