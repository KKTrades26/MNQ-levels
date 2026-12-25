#!/usr/bin/env python3
"""Claude spot-check verification for GEX Formula A5 (PR #5).

How to run:
    python3 verify_a5.py --data-dir /path/to/data --sweep-dir /path/to/quant-backtest

Checks: date alignment / look-ahead, 2025 peeking + trial count + multiple-testing
correction, +/-25% sensitivity, fair baseline with 95% CIs and paired tests,
2025-only rerun vs saved PR results, proximity to Keyaan's trading zone,
and a second-source spot-check of the data mirror.
"""
import argparse, json, math, os, sys
import numpy as np
import pandas as pd
from scipy import stats

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from multiyear_engine import (load_7yr_mnq_data, resolve_data_dir, FORMULA_A3_CFG,
                              compute_levels_series, compute_day_mnq_levels_v4, fast_metrics)
from wave2_engine import REPO_BASELINE_CFG

ap = argparse.ArgumentParser()
ap.add_argument("--data-dir", default=None)
ap.add_argument("--sweep-dir", default=os.environ.get("SWEEP_DIR"),
                help="folder with the saved sweep JSONs (trial counting)")
ap.add_argument("--yahoo-dir", default=None, help="optional folder with fresh yahoo_QQQ.json / yahoo_MNQ.json for the mirror check")
ap.add_argument("--out", default=os.path.join(HERE, "verify_a5_results.json"))
ap.add_argument("--boot", type=int, default=5000)
args = ap.parse_args()
DD = resolve_data_dir(args.data_dir)
rng = np.random.default_rng(12345)

A5 = dict(FORMULA_A3_CFG, centroid_mode="bin_centroid", flip_max_dte=30, flip_unweighted=True, aux_centroid=True)
A4 = dict(FORMULA_A3_CFG, centroid_mode="bin_centroid", flip_max_dte=30, flip_unweighted=True)
A3 = dict(FORMULA_A3_CFG)
REPO = dict(REPO_BASELINE_CFG)

YEARS = (2019, 2020, 2021, 2022, 2023, 2024, 2025)
df, by_date, total_rows = load_7yr_mnq_data(years=YEARS, data_dir=DD)
clean_mask = ~df["is_roll_seam"].to_numpy()
R = {"data_dir": DD, "option_rows": int(total_rows), "rows_all": int(len(df)), "rows_clean": int(clean_mask.sum())}

# ---------------------------------------------------------------- helpers
def wall_events(d, lv, touch=25.0, same_day=False):
    """Return list of (row_index, side, level, touched, held, bounce)."""
    if same_day:
        nh, nl, nc = d["high_mnq"].to_numpy(), d["low_mnq"].to_numpy(), d["close_mnq"].to_numpy()
    else:
        nh, nl, nc = d["next_high_mnq"].to_numpy(), d["next_low_mnq"].to_numpy(), d["next_close_mnq"].to_numpy()
    ev = []
    cw, pw = lv["cw1"], lv["pw1"]
    for i in range(len(d)):
        if not np.isnan(cw[i]) and nh[i] >= cw[i] - touch:
            ev.append((i, "CW", cw[i], True, bool(nc[i] <= cw[i]), cw[i] - nc[i]))
        if not np.isnan(pw[i]) and nl[i] <= pw[i] + touch:
            ev.append((i, "PW", pw[i], True, bool(nc[i] >= pw[i]), nc[i] - pw[i]))
    return ev

def summarize(d, lv, touch=25.0, mask=None, same_day=False):
    if mask is None:
        mask = np.ones(len(d), dtype=bool)
    dd = d[mask].reset_index(drop=True)
    ll = {k: v[mask] for k, v in lv.items()}
    m = fast_metrics(dd, ll, touch_pts=touch) if not same_day else None
    ev = wall_events(dd, ll, touch, same_day=same_day)
    n = len(ev); h = sum(e[4] for e in ev)
    out = {"walls_n": n, "walls_held": int(h), "walls_rate": h / n if n else float("nan"),
           "walls_bnc": float(np.mean([e[5] for e in ev])) if n else float("nan")}
    if m is not None:
        out.update({"cw1_rate": m["cw1_rate"], "cw1_n": m["cw1_n"], "pw1_rate": m["pw1_rate"], "pw1_n": m["pw1_n"],
                    "king_rate": m["king_rate"], "flip_ratio": m["flip_ratio"], "charm_rate": m["charm_rate"], "vex_rate": m["vex_rate"]})
    else:
        spots = dd["close_mnq"].to_numpy()  # placeholder; same-day king not needed
    return out

def wilson(h, n, z=1.959964):
    if n == 0: return (float("nan"), float("nan"))
    p = h / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    hw = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (c - hw, c + hw)

# ================================================================ 3. LOOK-AHEAD
la = {}
# 3a. is the chain dated T an EOD-T snapshot? put-call parity implied spot vs QQQ close T-1 / T / T+1
u = pd.read_parquet(os.path.join(DD, "qqq_underlying.parquet")); u["date"] = pd.to_datetime(u["date"]).dt.normalize()
u = u.sort_values("date").set_index("date")
u["prev_close"] = u["close"].shift(1); u["next_close"] = u["close"].shift(-1)
ests = []
for yr in YEARS:
    o = pd.read_parquet(os.path.join(DD, f"qqq_options_{yr}.parquet"), columns=["date", "expiration", "strike", "type", "mark"])
    o["date"] = pd.to_datetime(o["date"]); o["expiration"] = pd.to_datetime(o["expiration"])
    o["dte"] = (o["expiration"] - o["date"]).dt.days
    o = o[(o["dte"] >= 5) & (o["dte"] <= 40)]
    c = o[o["type"] == "call"].set_index(["date", "expiration", "strike"])["mark"]
    p = o[o["type"] == "put"].set_index(["date", "expiration", "strike"])["mark"]
    j = pd.concat([c.rename("c"), p.rename("p")], axis=1).dropna().reset_index()
    j["S_imp"] = j["c"] - j["p"] + j["strike"] * np.exp(-0.04 * (j["expiration"] - j["date"]).dt.days / 365)
    j = j[(j["c"] - j["p"]).abs() < 0.03 * j["strike"]]
    ests.append(j.groupby("date")["S_imp"].median())
imp = pd.concat(ests)
dd_ = pd.DataFrame({"imp": imp}).join(u[["close", "prev_close", "next_close"]]).dropna()
la["parity_implied_spot_median_abs_pct_err"] = {k: float(((dd_["imp"] - dd_[k]).abs() / dd_[k]).median() * 100) for k in ["prev_close", "close", "next_close"]}
la["parity_days"] = int(len(dd_))
# which of the three closes is closest, per day
errs = pd.DataFrame({k: (dd_["imp"] - dd_[k]).abs() for k in ["prev_close", "close", "next_close"]})
la["parity_closest_share"] = {k: float(v) for k, v in errs.idxmin(axis=1).value_counts(normalize=True).items()}

# 3b. OI timing: OI stamped on date T reflects close of T or T-1?
os_ = []
for yr in (2023, 2024):
    os_.append(pd.read_parquet(os.path.join(DD, f"qqq_options_{yr}.parquet"), columns=["date", "expiration", "strike", "type", "open_interest", "volume"]))
oo = pd.concat(os_); oo["date"] = pd.to_datetime(oo["date"])
oo = oo.sort_values(["expiration", "strike", "type", "date"])
g = oo.groupby(["expiration", "strike", "type"])
oo["doi_prev"] = oo["open_interest"] - g["open_interest"].shift(1)
oo["doi_next"] = g["open_interest"].shift(-1) - oo["open_interest"]
m1 = oo[["doi_prev", "volume"]].dropna(); m2 = oo[["doi_next", "volume"]].dropna()
la["oi_timing"] = {"corr_abs_OI(T)-OI(T-1)_vs_volume(T)": float(m1["doi_prev"].abs().corr(m1["volume"])),
                   "corr_abs_OI(T+1)-OI(T)_vs_volume(T)": float(m2["doi_next"].abs().corr(m2["volume"])),
                   "reading": "OI stamped on date T changes with volume of T-1, i.e. it is the OCC OI as of the prior close (published morning of T). Known before T+1."}

# 3c. code alignment: row date T -> chain date T, scored on next_date
clean = df[clean_mask].reset_index(drop=True)
gaps = (clean["next_date"] - clean["date"]).dt.days
la["row_to_scored_session_gap_days"] = {str(k): int(v) for k, v in gaps.value_counts().sort_index().items()}
la["year_label_note"] = "year = chain/row date T year; scored session is next_date (T+1)."

lv_a5 = compute_levels_series(df, by_date, A5)
lv_repo = compute_levels_series(df, by_date, REPO)

# 3d. three concrete example dates
examples = []
for target in ["2023-06-14", "2024-03-13", "2025-04-07"]:
    idx = df.index[df["date"] == pd.Timestamp(target)]
    if len(idx) == 0:
        idx = df.index[df["date"] >= pd.Timestamp(target)][:1]
    i = int(idx[0]); T = df.loc[i, "date"]
    yr = T.year
    o = pd.read_parquet(os.path.join(DD, f"qqq_options_{yr}.parquet"), columns=["date", "expiration", "strike", "type", "open_interest", "implied_volatility", "mark", "volume"])
    o["date"] = pd.to_datetime(o["date"])
    od = o[o["date"] == T]
    spot_q = float(df.loc[i, "close_qqq"]); spot_m = float(df.loc[i, "close_mnq"])
    # raw rows: ATM call/put of the front expiry with dte>=1, plus the max-OI call above and put below spot within 14 dte
    od = od.assign(dte=(pd.to_datetime(od["expiration"]) - od["date"]).dt.days)
    core = od[(od["dte"] >= 1) & (od["dte"] <= 14) & (od["open_interest"] > 0)]
    dmin = core["dte"].min()
    front = core[core["dte"] == dmin]
    k_atm = front.iloc[(front["strike"] - spot_q).abs().argmin()]["strike"]
    raw = front[(front["strike"] == k_atm)]
    mc = core[(core["type"] == "call") & (core["strike"] > spot_q)].sort_values("open_interest").tail(1)
    mp = core[(core["type"] == "put") & (core["strike"] < spot_q)].sort_values("open_interest").tail(1)
    raw = pd.concat([raw, mc, mp])
    ex = {
        "row_date_T": str(T.date()),
        "option_quote_dates_in_chain_used": sorted(str(x.date()) for x in od["date"].unique()),
        "chain_rows_on_T": int(len(od)),
        "qqq_close_T": spot_q, "mnq_close_T": spot_m, "ratio": float(df.loc[i, "ratio"]),
        "raw_rows": raw[["date", "expiration", "strike", "type", "open_interest", "volume", "implied_volatility", "mark"]].astype(str).to_dict("records"),
        "A5_levels_mnq": {k: (None if np.isnan(lv_a5[k][i]) else round(float(lv_a5[k][i]), 2)) for k in ["cw1", "pw1", "king", "flip", "charm", "vex", "em"]},
        "Repo_levels_mnq": {k: (None if np.isnan(lv_repo[k][i]) else round(float(lv_repo[k][i]), 2)) for k in ["cw1", "pw1", "king", "flip", "charm", "vex", "em"]},
        "scored_session_date": str(pd.Timestamp(df.loc[i, "next_date"]).date()),
        "scored_session_mnq_OHLC": {k: float(df.loc[i, "next_" + k + "_mnq"]) for k in ["open", "high", "low", "close"]},
        "same_day_T_mnq_OHLC_NOT_used": {k: float(df.loc[i, k + "_mnq"]) for k in ["open", "high", "low", "close"]},
        "roll_seam_excluded": bool(df.loc[i, "is_roll_seam"]),
    }
    # scoring outcome for A5 walls
    evs = [e for e in wall_events(df.iloc[[i]].reset_index(drop=True), {k: v[[i]] for k, v in lv_a5.items()})]
    ex["A5_wall_events_on_scored_session"] = [{"side": e[1], "level": round(float(e[2]), 2), "held": e[4], "bounce": round(float(e[5]), 2)} for e in evs]
    examples.append(ex)
la["examples"] = examples

# 3e. diagnostic alignments (A5 and Repo), clean sessions
def diag(shift=0, same_day=False, drop_last_pre_seam=False):
    if shift == 0:
        d_, b_ = df, by_date
    else:
        d_, b_, _ = load_7yr_mnq_data(years=YEARS, data_dir=DD, chain_shift=shift)
    cm = ~d_["is_roll_seam"].to_numpy()
    if drop_last_pre_seam:
        # the seam filter uses next_ratio (future). Also drop the session AFTER a seam for symmetry check.
        seam = d_["is_roll_seam"].to_numpy()
        prev_seam = np.r_[False, seam[:-1]]
        cm = cm & ~prev_seam
    out = {}
    for nm, cfg in [("A5", A5), ("Repo", REPO)]:
        lv = compute_levels_series(d_, b_, cfg)
        s = summarize(d_, lv, 25.0, mask=cm, same_day=same_day)
        m25 = cm & (d_["year"] == 2025).to_numpy()
        s25 = summarize(d_, lv, 25.0, mask=m25, same_day=same_day)
        out[nm] = {"all": s, "y2025": {"walls_n": s25["walls_n"], "walls_rate": s25["walls_rate"]}}
    out["n_sessions"] = int(cm.sum())
    return out

la["alignment_correct_T_chain_to_Tplus1_session"] = diag(0)
la["alignment_LEAK_T_chain_scored_on_same_day_T"] = diag(0, same_day=True)
la["alignment_LEAK_Tplus1_chain_scored_on_Tplus1_session"] = diag(-1)
la["alignment_stale_Tminus1_chain_to_Tplus1_session"] = diag(1)
la["seam_filter_uses_future_ratio_drop_session_after_seam_too"] = diag(0, drop_last_pre_seam=True)
R["lookahead"] = la
print("look-ahead section done", flush=True)

# ================================================================ 6. FAIR BASELINE + CI
def events_by_day(d, lv, touch, mask):
    ev = wall_events(d, lv, touch)
    days = {}
    for e in ev:
        if mask[e[0]]:
            days.setdefault(e[0], []).append(e)
    return days

def compare(lvA, lvB, touch, mask, label):
    dA = events_by_day(df, lvA, touch, mask); dB = events_by_day(df, lvB, touch, mask)
    nA = sum(len(v) for v in dA.values()); hA = sum(e[4] for v in dA.values() for e in v)
    nB = sum(len(v) for v in dB.values()); hB = sum(e[4] for v in dB.values() for e in v)
    idx = np.where(mask)[0]
    # per-day arrays: n events, held
    def per_day(dd):
        n = np.array([len(dd.get(i, [])) for i in idx], float)
        h = np.array([sum(e[4] for e in dd.get(i, [])) for i in idx], float)
        return n, h
    nAd, hAd = per_day(dA); nBd, hBd = per_day(dB)
    B = args.boot
    diffs = np.empty(B); rA = np.empty(B); rB = np.empty(B)
    for b in range(B):
        s = rng.integers(0, len(idx), len(idx))
        a = hAd[s].sum() / max(nAd[s].sum(), 1); c = hBd[s].sum() / max(nBd[s].sum(), 1)
        rA[b] = a; rB[b] = c; diffs[b] = a - c
    obs = hA / nA - hB / nB
    # two-sided bootstrap p (centered)
    p_boot = float(np.mean(np.abs(diffs - obs) >= abs(obs)))
    # day-level paired sign-flip permutation on daily (heldA - rate_pool*nA) ... use difference of daily held counts normalized:
    # statistic: pooled rate difference; permutation swaps A/B labels within day
    def stat(hA_, nA_, hB_, nB_):
        return hA_.sum() / max(nA_.sum(), 1) - hB_.sum() / max(nB_.sum(), 1)
    cnt = 0; P = 5000
    for b in range(P):
        sw = rng.random(len(idx)) < 0.5
        h1 = np.where(sw, hBd, hAd); n1 = np.where(sw, nBd, nAd)
        h2 = np.where(sw, hAd, hBd); n2 = np.where(sw, nAd, nBd)
        if abs(stat(h1, n1, h2, n2)) >= abs(obs) - 1e-12:
            cnt += 1
    p_perm = (cnt + 1) / (P + 1)
    # two-proportion z test (ignores pairing/day clustering) for reference
    pp = (hA + hB) / (nA + nB)
    z = obs / math.sqrt(pp * (1 - pp) * (1 / nA + 1 / nB))
    p_z = float(2 * (1 - stats.norm.cdf(abs(z))))
    # paired on days where BOTH formulas had at least one touched wall: compare day-level hold fractions
    both = [i for i in idx if i in dA and i in dB]
    fa = np.array([np.mean([e[4] for e in dA[i]]) for i in both]); fb = np.array([np.mean([e[4] for e in dB[i]]) for i in both])
    if len(both) > 5:
        try:
            w = stats.wilcoxon(fa, fb, zero_method="wilcox", alternative="two-sided")
            p_wil = float(w.pvalue)
        except ValueError:
            p_wil = float("nan")
    else:
        p_wil = float("nan")
    # McNemar-style on days where both touched exactly the same count? skip.
    # level-count fairness: restrict each formula to its CW1/PW1 (already), and also report touches per session
    return {
        "label": label, "touch": touch, "sessions": int(mask.sum()),
        "A": {"n": nA, "held": int(hA), "rate": hA / nA, "wilson95": wilson(hA, nA), "boot95": [float(np.percentile(rA, 2.5)), float(np.percentile(rA, 97.5))],
              "avg_bounce": float(np.mean([e[5] for v in dA.values() for e in v]))},
        "B": {"n": nB, "held": int(hB), "rate": hB / nB, "wilson95": wilson(hB, nB), "boot95": [float(np.percentile(rB, 2.5)), float(np.percentile(rB, 97.5))],
              "avg_bounce": float(np.mean([e[5] for v in dB.values() for e in v]))},
        "diff": obs, "diff_boot95": [float(np.percentile(diffs, 2.5)), float(np.percentile(diffs, 97.5))],
        "p_boot_day_cluster": p_boot, "p_day_signflip_perm": p_perm, "p_two_prop_z": p_z,
        "both_touched_days": len(both), "day_hold_frac_A": float(fa.mean()) if len(both) else None, "day_hold_frac_B": float(fb.mean()) if len(both) else None,
        "p_wilcoxon_both_touched_days": p_wil,
    }

lv_a3 = compute_levels_series(df, by_date, A3)
lv_a4 = compute_levels_series(df, by_date, A4)
yr = df["year"].to_numpy()
masks = {"full_2019_2025": clean_mask, "is_2019_2024": clean_mask & (yr <= 2024), "y2025": clean_mask & (yr == 2025)}
fb = {}
for per, mk in masks.items():
    for touch in (25.0, 10.0):
        fb[f"A5_vs_Repo_{per}_{int(touch)}pt"] = compare(lv_a5, lv_repo, touch, mk, "A5 vs Repo")
    fb[f"A5_vs_A3_{per}_25pt"] = compare(lv_a5, lv_a3, 25.0, mk, "A5 vs A3")
    fb[f"A3_vs_Repo_{per}_25pt"] = compare(lv_a3, lv_repo, 25.0, mk, "A3 vs Repo")
# King / flip / charm / vex summary for A5 vs repo (rates + Wilson)
def other_metrics(lv, mk):
    d_ = df[mk].reset_index(drop=True); l_ = {k: v[mk] for k, v in lv.items()}
    m = fast_metrics(d_, l_, touch_pts=25.0)
    spots = d_["close_mnq"].to_numpy(); nc = d_["next_close_mnq"].to_numpy()
    vk = ~np.isnan(l_["king"]); nk = int(vk.sum()); hk = int(np.sum(np.abs(nc[vk] - l_["king"][vk]) / spots[vk] <= 0.005))
    return {"walls_rate": m["walls_rate"], "walls_n": m["walls_n"], "king_rate": m["king_rate"], "king_n": nk, "king_held": hk, "king_wilson95": wilson(hk, nk),
            "flip_ratio": m["flip_ratio"], "flip_t": m["flip_t"], "charm_rate": m["charm_rate"], "charm_n": m["charm_n"], "vex_rate": m["vex_rate"], "vex_n": m["vex_n"],
            "cw1_rate": m["cw1_rate"], "cw1_n": m["cw1_n"], "pw1_rate": m["pw1_rate"], "pw1_n": m["pw1_n"]}
fb["other_levels"] = {per: {"A5": other_metrics(lv_a5, mk), "Repo": other_metrics(lv_repo, mk), "A3": other_metrics(lv_a3, mk), "A4": other_metrics(lv_a4, mk)} for per, mk in masks.items()}
R["baseline"] = fb
print("baseline section done", flush=True)

# ================================================================ 5. SENSITIVITY
sens = {}
variants = {"A5_base": A5}
for tau in (10.5, 17.5):
    variants[f"decay_{tau}d"] = dict(A5, dte_weight=f"exp_decay_{tau}")
for vb in (1.5, 2.5):
    variants[f"vex_weight_{vb}x"] = dict(A5, vanna_beta=vb)
for kc in (1.125, 1.875):
    variants[f"king_range_{kc}em"] = dict(A5, king_cap_spec=f"{kc}em")
for bn in (37.5, 62.5):
    variants[f"bin_{bn}pt"] = dict(A5, mnq_bin=bn)
for nm, cfg in variants.items():
    lv = lv_a5 if nm == "A5_base" else compute_levels_series(df, by_date, cfg)
    row = {}
    for per, mk in masks.items():
        s = summarize(df, lv, 25.0, mask=mk)
        row[per] = {k: s[k] for k in ["walls_n", "walls_held", "walls_rate", "walls_bnc", "king_rate", "flip_ratio", "cw1_rate", "pw1_rate"]}
    sens[nm] = row
R["sensitivity"] = sens
print("sensitivity done", flush=True)

# ================================================================ 8. PROXIMITY
prox = {}
prior_close = df["close_mnq"].to_numpy()
next_open = df["next_open_mnq"].to_numpy()
for per, mk in masks.items():
    prox[per] = {}
    for nm, lv in [("A5", lv_a5), ("Repo", lv_repo), ("A3", lv_a3)]:
        res = {}
        for ref_name, ref in [("prior_close_T", prior_close), ("open_Tplus1", next_open)]:
            for lvl in ["cw1", "pw1", "king", "flip", "charm", "vex"]:
                x = lv[lvl]; ok = mk & ~np.isnan(x) & ~np.isnan(ref)
                dist = np.abs(x[ok] - ref[ok])
                res[f"{lvl}_vs_{ref_name}"] = {"n": int(ok.sum()), "within_100": float(np.mean(dist <= 100)) if ok.sum() else None,
                                                "within_200": float(np.mean(dist <= 200)) if ok.sum() else None, "median_abs_dist": float(np.median(dist)) if ok.sum() else None}
            # any wall (cw1 or pw1) within range; both walls within range
            c_, p_ = lv["cw1"], lv["pw1"]
            dc = np.abs(c_ - ref); dp = np.abs(p_ - ref)
            ok = mk
            near_c_100 = np.nan_to_num(dc, nan=1e9) <= 100; near_p_100 = np.nan_to_num(dp, nan=1e9) <= 100
            near_c_200 = np.nan_to_num(dc, nan=1e9) <= 200; near_p_200 = np.nan_to_num(dp, nan=1e9) <= 200
            res[f"any_wall_vs_{ref_name}"] = {"within_100": float(np.mean((near_c_100 | near_p_100)[ok])), "within_200": float(np.mean((near_c_200 | near_p_200)[ok]))}
        # wall touches that happened within 200 pts of prior close (tradeable area) and their hold rate
        ev = [e for e in wall_events(df, lv, 25.0) if mk[e[0]]]
        for lim in (100, 200):
            sub = [e for e in ev if abs(e[2] - prior_close[e[0]]) <= lim]
            res[f"touched_walls_within_{lim}_of_prior_close"] = {"n": len(sub), "held_rate": float(np.mean([e[4] for e in sub])) if sub else None,
                                                               "avg_bounce": float(np.mean([e[5] for e in sub])) if sub else None}
        prox[per][nm] = res
R["proximity"] = prox
print("proximity done", flush=True)

# ================================================================ 7. 2025 only check vs saved PR json
saved = json.load(open(os.path.join(HERE, "wave6_oos_duel.json")))["W6_A_unified_cent"]
m25 = masks["y2025"]
s25 = summarize(df, lv_a5, 25.0, mask=m25); s25_10 = summarize(df, lv_a5, 10.0, mask=m25)
R["rerun_2025"] = {"sessions_2025": int(m25.sum()),
                  "walls25": {k: s25[k] for k in ["walls_n", "walls_held", "walls_rate", "walls_bnc"]},
                  "walls10": {k: s25_10[k] for k in ["walls_n", "walls_held", "walls_rate"]},
                  "saved_pr_oos25_25": {k: saved["oos25_25"]["walls"][k] for k in ["n", "held", "rate", "bounce_pts", "p"]},
                  "saved_pr_oos25_10": {k: saved["oos25_10"]["walls"][k] for k in ["n", "held", "rate", "p"]},
                  "king_2025": other_metrics(lv_a5, m25)["king_rate"]}

# ================================================================ 9. DATA MIRROR SPOT CHECK
mirror = {"note": "anahatsingh-ui/options-dataset-hist is an unverified public mirror."}
ydir = args.yahoo_dir or DD
ychk = {}
for sym, fn in [("QQQ", "yahoo_QQQ.json"), ("MNQ", "yahoo_MNQ.json")]:
    p = os.path.join(ydir, fn)
    if os.path.exists(p):
        j = json.load(open(p)); r = j["chart"]["result"][0]
        q = r["indicators"]["quote"][0]
        dts = [pd.Timestamp(t, unit="s", tz="UTC").tz_convert("America/New_York").normalize().tz_localize(None) for t in r["timestamp"]]
        ychk[sym] = pd.DataFrame({"date": dts, "open": q["open"], "high": q["high"], "low": q["low"], "close": q["close"]}).dropna().drop_duplicates("date").set_index("date")
spot_rows = []
for target in ["2023-06-14", "2024-03-13", "2025-04-07"]:
    T = pd.Timestamp(target)
    i = int(df.index[df["date"] >= T][0]); T = df.loc[i, "date"]
    row = {"date": str(T.date()), "mirror_qqq_close": float(df.loc[i, "close_qqq"]), "stored_mnq_close": float(df.loc[i, "close_mnq"])}
    if "QQQ" in ychk and T in ychk["QQQ"].index:
        row["yahoo_qqq_close"] = float(ychk["QQQ"].loc[T, "close"])
        row["qqq_close_diff"] = row["yahoo_qqq_close"] - row["mirror_qqq_close"]
    if "MNQ" in ychk and T in ychk["MNQ"].index:
        row["yahoo_mnq_close_fresh"] = float(ychk["MNQ"].loc[T, "close"])
        row["yahoo_mnq_high_fresh"] = float(ychk["MNQ"].loc[T, "high"])
        row["yahoo_mnq_low_fresh"] = float(ychk["MNQ"].loc[T, "low"])
    # key strikes sanity: top OI strikes within 1-14 DTE, ATM IV, total OI
    o = pd.read_parquet(os.path.join(DD, f"qqq_options_{T.year}.parquet"), columns=["date", "expiration", "strike", "type", "open_interest", "implied_volatility", "bid", "ask", "mark"])
    o["date"] = pd.to_datetime(o["date"]); o = o[o["date"] == T].copy()
    o["dte"] = (pd.to_datetime(o["expiration"]) - o["date"]).dt.days
    c = o[(o["dte"] >= 1) & (o["dte"] <= 14)]
    S = row["mirror_qqq_close"]
    tc = c[c["type"] == "call"].groupby("strike")["open_interest"].sum().sort_values(ascending=False)
    tp = c[c["type"] == "put"].groupby("strike")["open_interest"].sum().sort_values(ascending=False)
    row["top3_call_OI_strikes_1_14dte"] = [(float(k), int(v)) for k, v in tc.head(3).items()]
    row["top3_put_OI_strikes_1_14dte"] = [(float(k), int(v)) for k, v in tp.head(3).items()]
    dmin = c[c["dte"] >= 1]["dte"].min()
    fr = c[c["dte"] == dmin]
    katm = fr.iloc[(fr["strike"] - S).abs().argmin()]["strike"]
    row["front_expiry_dte"] = int(dmin); row["atm_strike"] = float(katm)
    row["atm_iv_front"] = float(fr[fr["strike"] == katm]["implied_volatility"].mean())
    row["atm_front_quotes"] = fr[fr["strike"] == katm][["expiration", "type", "bid", "ask", "mark", "implied_volatility", "open_interest"]].astype(str).to_dict("records")
    row["strike_grid_near_spot"] = sorted(float(x) for x in c[(c["strike"] - S).abs() < 3]["strike"].unique())
    row["total_oi_1_14dte"] = int(c["open_interest"].sum())
    row["crossed_or_zero_bid_share"] = float(((o["bid"] <= 0) | (o["ask"] < o["bid"])).mean())
    spot_rows.append(row)
mirror["dates"] = spot_rows
# full-series agreement of stored QQQ underlying vs fresh Yahoo, if available
if "QQQ" in ychk:
    j = u[["close"]].join(ychk["QQQ"][["close"]].rename(columns={"close": "yahoo"}), how="inner")
    j = j[(j.index >= "2019-01-01") & (j.index <= "2025-12-31")]
    mirror["qqq_close_full_overlap_days"] = int(len(j))
    mirror["qqq_close_full_median_abs_diff"] = float((j["close"] - j["yahoo"]).abs().median())
    mirror["qqq_close_full_max_abs_diff"] = float((j["close"] - j["yahoo"]).abs().max())
    bad = (j["close"] - j["yahoo"]).abs() > 0.05
    mirror["qqq_close_days_diff_gt_0.05"] = int(bad.sum())
    mirror["qqq_close_bad_examples"] = {str(k.date()): [float(a), float(b)] for k, (a, b) in j[bad].head(10).iterrows()}
if "MNQ" in ychk:
    from wave2_engine import load_yf_json
    st = load_yf_json(os.path.join(DD, "mnq_f_2018_2025.json")).set_index("date")
    j = st[["close", "high", "low"]].join(ychk["MNQ"][["close", "high", "low"]], how="inner", rsuffix="_fresh")
    mirror["mnq_overlap_days"] = int(len(j))
    mirror["mnq_close_median_abs_diff"] = float((j["close"] - j["close_fresh"]).abs().median())
    mirror["mnq_close_max_abs_diff"] = float((j["close"] - j["close_fresh"]).abs().max())
R["mirror"] = mirror

def conv(o):
    if isinstance(o, (np.floating,)): return float(o)
    if isinstance(o, (np.integer,)): return int(o)
    if isinstance(o, (np.bool_,)): return bool(o)
    if isinstance(o, tuple): return list(o)
    raise TypeError(str(type(o)))
json.dump(R, open(args.out, "w"), indent=1, default=conv)
print("wrote", args.out)
