import math
import json
import numpy as np
import pandas as pd
from scipy import stats
from scipy.special import ndtr

from wave2_engine import (
    RATE,
    CONTRACT,
    MIN_GAP_MNQ,
    N_WALLS,
    N_PERM,
    FORMULA_A1_CFG,
    REPO_BASELINE_CFG,
    load_3yr_mnq_data_wave2,
    bs_greeks_vec,
    pick_walls_arr,
    map_qqq_to_mnq,
    smooth_profile,
    _resolve_dist,
    _resolve_min_dist,
    perm_hold_test,
    perm_combined_walls,
)

FORMULA_A2_CFG = dict(
    min_dte=1, max_dte=14, dte_weight="equal", oi_mode="oi",
    wall_mode="net_gex", wall_cap_pct=0.05, king_cap_pct=0.05,
    mnq_bin=50.0, flip_mode="spot_sweep",
    charm_cap_pct="1em", vex_cap_pct="1em", charm_t_floor_days=2.0,
    em_mode="atm_iv_sqrt252", conv_mode="close_ratio",
    vanna_beta=2.0, wall_cap_spec="2.0em", flip_wide_grid=True,
)


def _compute_em_qqq(spot_qqq, K, D, IV, mark, is_call, oi, core_d, em_mode):
    cands_mask = core_d & (D >= 1)
    if not np.any(cands_mask):
        cands_mask = core_d
    dmin = int(D[cands_mask].min())
    near_mask = cands_mask & (D == dmin)
    near_K = K[near_mask]
    near_IV = IV[near_mask]
    atm_k = near_K[np.argmin(np.abs(near_K - spot_qqq))]
    atm_sel = near_K == atm_k
    atm_iv = float(np.mean(near_IV[atm_sel]))
    default_em = spot_qqq * atm_iv * math.sqrt(1.0 / 252.0)

    if em_mode == "atm_iv_sqrt252":
        return default_em

    if em_mode in ("straddle_085_dte", "straddle_100_dte"):
        near_mark = mark[near_mask]
        near_ic = is_call[near_mask]
        c_sel = atm_sel & (near_ic == 1)
        p_sel = atm_sel & (near_ic == 0)
        if np.any(c_sel) and np.any(p_sel):
            straddle = float(np.mean(near_mark[c_sel]) + np.mean(near_mark[p_sel]))
            if straddle > 0:
                # Trading days approximation: dmin * (252/365) or max(1, dmin) calendar days
                # Standard daily scaling from calendar DTE: straddle / sqrt(dmin * 252/365) or sqrt(dmin)
                scale = 0.85 if em_mode == "straddle_085_dte" else 1.00
                tdays = max(1.0, float(dmin) * (252.0 / 365.0))
                return scale * straddle / math.sqrt(tdays)
        return default_em

    if em_mode == "iv_1_7_avg":
        m = (D >= 1) & (D <= 7)
        if not np.any(m):
            return default_em
        ivs = []
        for dval in np.unique(D[m]):
            dm = m & (D == dval)
            dk = K[dm]
            ak = dk[np.argmin(np.abs(dk - spot_qqq))]
            ivs.append(float(np.mean(IV[dm][dk == ak])))
        if ivs:
            return spot_qqq * float(np.mean(ivs)) * math.sqrt(1.0 / 252.0)
        return default_em

    if em_mode == "iv_oi_weighted_1_7":
        m = (D >= 1) & (D <= 7) & (np.abs(K - spot_qqq) / spot_qqq <= 0.015)
        if np.any(m) and np.sum(oi[m]) > 0:
            w_iv = float(np.sum(IV[m] * oi[m]) / np.sum(oi[m]))
            return spot_qqq * w_iv * math.sqrt(1.0 / 252.0)
        return default_em

    return default_em


def _zscore_nonzero(arr):
    nz = arr != 0.0
    if np.sum(nz) < 3:
        return arr
    sd = float(np.std(arr[nz]))
    if sd <= 1e-12:
        return arr
    return arr / sd


def compute_day_mnq_levels_w3(spot_qqq, spot_mnq, ratio, ratio_5d, ch, cfg):
    min_dte = cfg.get("min_dte", 1)
    max_dte = cfg.get("max_dte", 14)
    pw_max_dte = cfg.get("pw_max_dte", max_dte)
    cw_max_dte = cfg.get("cw_max_dte", max_dte)
    flip_max_dte = cfg.get("flip_max_dte", max_dte)
    charm_max_dte = cfg.get("charm_max_dte", max_dte)
    vex_max_dte = cfg.get("vex_max_dte", max_dte)
    load_max_dte = max(max_dte, pw_max_dte, cw_max_dte, flip_max_dte, charm_max_dte, vex_max_dte)

    dte = ch["dte"]
    iv = ch["iv"]
    oi = ch["oi"]
    is_monthly = ch["is_monthly"]

    eff_oi = oi
    base_mask = (dte >= min_dte) & (dte <= load_max_dte) & (iv > 0.05) & (iv < 3.0) & (eff_oi > 0)
    if not np.any(base_mask):
        return None

    K = ch["strike"][base_mask]
    D = dte[base_mask]
    is_call = ch["is_call"][base_mask]
    is_mon = is_monthly[base_mask]
    IV = iv[base_mask]
    W_oi = eff_oi[base_mask]
    mark = ch["mark"][base_mask]

    T = np.maximum(D.astype(np.float64), 0.5) / 365.0

    dte_weight = cfg.get("dte_weight", "equal")
    if dte_weight == "equal":
        ew = np.ones_like(T)
    elif dte_weight == "inv_sqrt":
        ew = 1.0 / np.sqrt(np.maximum(D.astype(np.float64), 1.0))
    elif dte_weight == "exp_decay_7":
        ew = np.exp(-D.astype(np.float64) / 7.0)
    elif dte_weight == "exp_decay_10":
        ew = np.exp(-D.astype(np.float64) / 10.0)
    elif dte_weight == "exp_decay_14":
        ew = np.exp(-D.astype(np.float64) / 14.0)
    else:
        ew = np.ones_like(T)

    # Core mask
    core_d = D <= max_dte
    if not np.any(core_d):
        core_d = np.ones_like(D, dtype=bool)

    em_mode = cfg.get("em_mode", "atm_iv_sqrt252")
    em_qqq = _compute_em_qqq(spot_qqq, K, D, IV, mark, is_call, W_oi, core_d, em_mode)
    conv_mode = cfg.get("conv_mode", "close_ratio")
    em_mult = ratio_5d if conv_mode in ("ratio_5d", "additive_5d") else (40.0 if conv_mode == "additive_40x" else ratio)
    em_mnq = em_qqq * em_mult

    # Greeks
    gam, van, chm, abs_delta = bs_greeks_vec(spot_qqq, K, T, IV, is_call=is_call)
    charm_t_floor = cfg.get("charm_t_floor_days", 2.0)
    if charm_t_floor is not None:
        T_ch = np.maximum(D.astype(np.float64), float(charm_t_floor)) / 365.0
        _, _, chm = bs_greeks_vec(spot_qqq, K, T_ch, IV)

    # Dealer asymmetry (optional put_mult)
    put_mult = float(cfg.get("put_mult", 1.0))
    sign = np.where(is_call == 1, 1.0, -put_mult)

    gex_raw = sign * gam * W_oi * ew * CONTRACT * spot_qqq * spot_qqq * 0.01
    charm_raw = sign * chm * W_oi * ew * CONTRACT * spot_qqq
    vex_raw = sign * van * W_oi * ew * CONTRACT * spot_qqq * 0.01

    # Project strikes to MNQ space
    K_mnq = map_qqq_to_mnq(K, spot_qqq, spot_mnq, ratio, ratio_5d, conv_mode)
    mnq_bin = cfg.get("mnq_bin", 50.0)
    if mnq_bin and mnq_bin > 0:
        K_agg = np.round(K_mnq / mnq_bin) * mnq_bin
    else:
        K_agg = K_mnq

    uniq_k, inv = np.unique(K_agg, return_inverse=True)
    n_k = len(uniq_k)

    # Gamma Flip FIRST (so regime-aware wall range can use it!)
    flip_mode = cfg.get("flip_mode", "spot_sweep")
    flip_wide = cfg.get("flip_wide_grid", True)
    flip_vanna_w = float(cfg.get("flip_vanna_w", 0.0))
    flip_grid_pts = int(cfg.get("flip_grid_pts", 151 if flip_wide else 81))
    flip_mnq = np.nan

    if flip_mode == "spot_sweep":
        k_lo, k_hi = (0.70, 1.30) if flip_wide else (0.75, 1.25)
        flip_dmask = D <= flip_max_dte
        fmask = flip_dmask & (K >= spot_qqq * k_lo) & (K <= spot_qqq * k_hi)
        if not np.any(fmask):
            fmask = flip_dmask
        Kf = K[fmask]
        IVf = IV[fmask]
        Tf = T[fmask]
        sign_f = sign[fmask]
        Wf_base = sign_f * W_oi[fmask] * (1.0 if cfg.get("flip_unweighted", False) else ew[fmask]) * CONTRACT * 0.01
        grid = spot_qqq * (np.linspace(0.85, 1.15, flip_grid_pts) if flip_wide else np.linspace(0.92, 1.08, flip_grid_pts))
        S_col = grid[:, None]
        sqT = np.sqrt(Tf)[None, :]
        IV_grid = IVf[None, :]
        den_f = IV_grid * sqT
        d1_f = (np.log(S_col / Kf[None, :]) + (RATE + 0.5 * IV_grid ** 2) * Tf[None, :]) / den_f
        phi_f = np.exp(-0.5 * d1_f * d1_f) / math.sqrt(2.0 * math.pi)
        # GEX(S) = sum(phi * S / den * Wf_base)  (note gamma = phi/(S*den), times S^2 -> phi*S/den)
        tot_g = np.sum((phi_f * S_col / den_f) * Wf_base[None, :], axis=1)
        if flip_vanna_w != 0.0:
            d2_f = d1_f - den_f
            # VEX(S) = sum((-phi * d2 / IV) * S * Wf_base)
            tot_v = np.sum(((-phi_f * d2_f / IV_grid) * S_col) * Wf_base[None, :], axis=1)
            tot_g = tot_g + flip_vanna_w * tot_v
        best_dist = None
        flip_qqq = np.nan
        for i in range(len(grid) - 1):
            g1, g2 = tot_g[i], tot_g[i + 1]
            if g1 == 0.0 or (g1 < 0) != (g2 < 0):
                x = grid[i] if g1 == g2 else grid[i] + (grid[i + 1] - grid[i]) * (0.0 - g1) / (g2 - g1)
                dist = abs(x - spot_qqq)
                if best_dist is None or dist < best_dist:
                    best_dist = dist
                    flip_qqq = float(x)
        if not np.isnan(flip_qqq):
            flip_mnq = float(map_qqq_to_mnq(flip_qqq, spot_qqq, spot_mnq, ratio, ratio_5d, conv_mode))

    # Profiles by strike bin
    call_gex = np.where(core_d & (is_call == 1), gex_raw, 0.0)
    put_gex = np.where(core_d & (is_call == 0), gex_raw, 0.0)
    call_vex = np.where(core_d & (is_call == 1), vex_raw, 0.0)
    put_vex = np.where(core_d & (is_call == 0), vex_raw, 0.0)
    gex_wk = np.where(core_d, gex_raw, 0.0)
    vex_wk = np.where(core_d, vex_raw, 0.0)
    chm_wk = np.where(core_d, charm_raw, 0.0)

    s_call = np.bincount(inv, weights=call_gex, minlength=n_k)
    s_put = np.bincount(inv, weights=put_gex, minlength=n_k)
    s_net = s_call + s_put
    s_gross = np.abs(s_call) + np.abs(s_put)
    s_call_vex = np.bincount(inv, weights=call_vex, minlength=n_k)
    s_put_vex = np.bincount(inv, weights=put_vex, minlength=n_k)
    s_vex_wk = np.bincount(inv, weights=vex_wk, minlength=n_k)
    s_chm_wk = np.bincount(inv, weights=chm_wk, minlength=n_k)

    vanna_beta = float(cfg.get("vanna_beta", 2.0))
    vanna_beta_cw = float(cfg.get("vanna_beta_cw", vanna_beta))
    vanna_beta_pw = float(cfg.get("vanna_beta_pw", vanna_beta))
    charm_beta = float(cfg.get("charm_beta", 0.0))
    flow_norm = cfg.get("flow_norm", False)

    if flow_norm:
        s_net_n = _zscore_nonzero(s_net)
        s_vex_n = _zscore_nonzero(s_vex_wk)
        s_chm_n = _zscore_nonzero(s_chm_wk)
        s_flow = s_net_n + vanna_beta * s_vex_n + charm_beta * s_chm_n
        s_flow_cw = s_net_n + vanna_beta_cw * s_vex_n + charm_beta * s_chm_n
        s_flow_pw = s_net_n + vanna_beta_pw * s_vex_n + charm_beta * s_chm_n
    else:
        s_flow = s_net + vanna_beta * s_vex_wk + charm_beta * s_chm_wk
        s_flow_cw = s_net + vanna_beta_cw * s_vex_wk + charm_beta * s_chm_wk
        s_flow_pw = s_net + vanna_beta_pw * s_vex_wk + charm_beta * s_chm_wk

    wall_mode = cfg.get("wall_mode", "net_gex")
    if wall_mode == "pure_side_vanna":
        s_flow_cw = s_call + vanna_beta_cw * s_call_vex
        s_flow_pw = s_put + vanna_beta_pw * s_put_vex

    # Charm & VEX level profiles (with optional separate max_dte)
    s_charm = np.bincount(inv, weights=np.where(D <= charm_max_dte, charm_raw, 0.0), minlength=n_k)
    s_vex = np.bincount(inv, weights=np.where(D <= vex_max_dte, vex_raw, 0.0), minlength=n_k)

    # Regime-aware wall cap (optional)
    regime_caps = cfg.get("regime_wall_caps", None)  # tuple (pos_gex_spec, neg_gex_spec)
    if regime_caps is not None and not np.isnan(flip_mnq):
        wall_cap_spec = regime_caps[0] if spot_mnq >= flip_mnq else regime_caps[1]
    else:
        wall_cap_spec = cfg.get("wall_cap_spec", cfg.get("wall_cap_pct", 0.05))

    cw_cap_spec = cfg.get("cw_cap_spec", wall_cap_spec)
    pw_cap_spec = cfg.get("pw_cap_spec", wall_cap_spec)

    cw_cap_pts = _resolve_dist(cw_cap_spec, spot_mnq, em_mnq)
    pw_cap_pts = _resolve_dist(pw_cap_spec, spot_mnq, em_mnq)

    above_mask = uniq_k >= spot_mnq
    below_mask = uniq_k <= spot_mnq
    if cw_cap_pts is not None:
        above_mask = above_mask & (uniq_k <= spot_mnq + cw_cap_pts)
    if pw_cap_pts is not None:
        below_mask = below_mask & (uniq_k >= spot_mnq - pw_cap_pts)

    if not np.any(above_mask):
        above_mask = uniq_k >= spot_mnq
    if not np.any(below_mask):
        below_mask = uniq_k <= spot_mnq
    if not np.any(above_mask):
        above_mask = np.ones(n_k, dtype=bool)
    if not np.any(below_mask):
        below_mask = np.ones(n_k, dtype=bool)

    if wall_mode == "call_put_only":
        cw = pick_walls_arr(uniq_k[above_mask], s_call[above_mask], biggest_first=True)
        pw = pick_walls_arr(uniq_k[below_mask], s_put[below_mask], biggest_first=False)
    else:
        cw = pick_walls_arr(uniq_k[above_mask], s_flow_cw[above_mask], biggest_first=True)
        pw = pick_walls_arr(uniq_k[below_mask], s_flow_pw[below_mask], biggest_first=False)

    # King in MNQ space
    king_cap_spec = cfg.get("king_cap_spec", cfg.get("king_cap_pct", 0.05))
    king_cap_pts = _resolve_dist(king_cap_spec, spot_mnq, em_mnq)
    if king_cap_pts is not None:
        km = np.abs(uniq_k - spot_mnq) <= king_cap_pts
        if not np.any(km):
            km = np.ones(n_k, dtype=bool)
    else:
        km = np.ones(n_k, dtype=bool)

    king_mode = cfg.get("king_mode", "abs_flow")
    if king_mode == "abs_flow":
        king = float(uniq_k[km][np.argmax(np.abs(s_flow[km]))])
    elif king_mode == "abs_net":
        king = float(uniq_k[km][np.argmax(np.abs(s_net[km]))])
    elif king_mode == "gross_gex":
        king = float(uniq_k[km][np.argmax(s_gross[km])])
    elif king_mode == "pos_flow":
        king = float(uniq_k[km][np.argmax(s_flow[km])])
    else:
        king = float(uniq_k[km][np.argmax(np.abs(s_flow[km]))])

    # Charm & VEX in MNQ space
    def pick_greek_lvl(arr, cap_spec):
        cap_pts = _resolve_dist(cap_spec, spot_mnq, em_mnq)
        if cap_pts is not None:
            m = np.abs(uniq_k - spot_mnq) <= cap_pts
        else:
            m = np.ones(n_k, dtype=bool)
        if not np.any(m):
            m = np.ones(n_k, dtype=bool)
        return float(uniq_k[m][np.argmax(np.abs(arr[m]))])

    charm_lvl = pick_greek_lvl(s_charm, cfg.get("charm_cap_pct", "1em"))
    vex_lvl = pick_greek_lvl(s_vex, cfg.get("vex_cap_pct", "1em"))

    return {
        "cw1": cw[0], "cw2": cw[1],
        "pw1": pw[0], "pw2": pw[1],
        "king": king,
        "charm": charm_lvl,
        "vex": vex_lvl,
        "flip": flip_mnq,
        "em": float(em_mnq),
        "net_gex": float(np.sum(s_net)),
    }


def compute_practical_trader_stats(cw1, pw1, spots, nh, nl, nc, touch_pts=25.0, stop_pts=30.0):
    """Practical MNQ reaction stats for Keyaan's ~30-pt stop / ~100-pt target style."""
    def _side_stats(lv, is_res):
        valid = ~np.isnan(lv)
        L = lv[valid]
        H = nh[valid]
        Lo = nl[valid]
        C = nc[valid]
        if is_res:
            touched = H >= (L - touch_pts)
            overshoot = np.maximum(0.0, H[touched] - L[touched])
            close_bnc = L[touched] - C[touched]
        else:
            touched = Lo <= (L + touch_pts)
            overshoot = np.maximum(0.0, L[touched] - Lo[touched])
            close_bnc = C[touched] - L[touched]
        nt = int(np.sum(touched))
        if nt == 0:
            return {"n": 0}
        surv30 = overshoot <= stop_pts
        return {
            "n": nt,
            "survived_30pt_stop": int(np.sum(surv30)),
            "survived_30pt_stop_rate": float(np.mean(surv30)),
            "close_bnc_ge_30": int(np.sum(close_bnc >= 30.0)),
            "close_bnc_ge_30_rate": float(np.mean(close_bnc >= 30.0)),
            "close_bnc_ge_50": int(np.sum(close_bnc >= 50.0)),
            "close_bnc_ge_50_rate": float(np.mean(close_bnc >= 50.0)),
            "close_bnc_ge_100": int(np.sum(close_bnc >= 100.0)),
            "close_bnc_ge_100_rate": float(np.mean(close_bnc >= 100.0)),
            "surv30_and_bnc30": int(np.sum(surv30 & (close_bnc >= 30.0))),
            "surv30_and_bnc30_rate": float(np.mean(surv30 & (close_bnc >= 30.0))),
            "surv30_and_bnc50": int(np.sum(surv30 & (close_bnc >= 50.0))),
            "surv30_and_bnc50_rate": float(np.mean(surv30 & (close_bnc >= 50.0))),
            "surv30_and_bnc100": int(np.sum(surv30 & (close_bnc >= 100.0))),
            "surv30_and_bnc100_rate": float(np.mean(surv30 & (close_bnc >= 100.0))),
            "mean_overshoot_pts": float(np.mean(overshoot)),
            "median_overshoot_pts": float(np.median(overshoot)),
            "mean_close_bnc_pts": float(np.mean(close_bnc)),
        }

    cw_s = _side_stats(cw1, True)
    pw_s = _side_stats(pw1, False)

    # Combined
    vc = ~np.isnan(cw1)
    vp = ~np.isnan(pw1)
    tc = nh[vc] >= (cw1[vc] - touch_pts)
    tp = nl[vp] <= (pw1[vp] + touch_pts)
    ov_all = np.concatenate([
        np.maximum(0.0, nh[vc][tc] - cw1[vc][tc]),
        np.maximum(0.0, pw1[vp][tp] - nl[vp][tp]),
    ])
    cb_all = np.concatenate([
        cw1[vc][tc] - nc[vc][tc],
        nc[vp][tp] - pw1[vp][tp],
    ])
    nt = len(ov_all)
    if nt > 0:
        s30 = ov_all <= stop_pts
        all_s = {
            "n": nt,
            "survived_30pt_stop": int(np.sum(s30)),
            "survived_30pt_stop_rate": float(np.mean(s30)),
            "close_bnc_ge_30": int(np.sum(cb_all >= 30.0)),
            "close_bnc_ge_30_rate": float(np.mean(cb_all >= 30.0)),
            "close_bnc_ge_50": int(np.sum(cb_all >= 50.0)),
            "close_bnc_ge_50_rate": float(np.mean(cb_all >= 50.0)),
            "close_bnc_ge_100": int(np.sum(cb_all >= 100.0)),
            "close_bnc_ge_100_rate": float(np.mean(cb_all >= 100.0)),
            "surv30_and_bnc30": int(np.sum(s30 & (cb_all >= 30.0))),
            "surv30_and_bnc30_rate": float(np.mean(s30 & (cb_all >= 30.0))),
            "surv30_and_bnc50": int(np.sum(s30 & (cb_all >= 50.0))),
            "surv30_and_bnc50_rate": float(np.mean(s30 & (cb_all >= 50.0))),
            "surv30_and_bnc100": int(np.sum(s30 & (cb_all >= 100.0))),
            "surv30_and_bnc100_rate": float(np.mean(s30 & (cb_all >= 100.0))),
            "mean_overshoot_pts": float(np.mean(ov_all)),
            "median_overshoot_pts": float(np.median(ov_all)),
            "mean_close_bnc_pts": float(np.mean(cb_all)),
        }
    else:
        all_s = {"n": 0}

    return {"all_walls": all_s, "cw1": cw_s, "pw1": pw_s}


def evaluate_config_w3(df_split, by_date, cfg, touch_pts=10.0, seed=42, include_trader_stats=False):
    n = len(df_split)
    spots = df_split["close_mnq"].to_numpy(dtype=np.float64)
    qqqs = df_split["close_qqq"].to_numpy(dtype=np.float64)
    ratios = df_split["ratio"].to_numpy(dtype=np.float64)
    ratios_5d = df_split["ratio_5d"].to_numpy(dtype=np.float64)
    dates = df_split["date"].to_list()
    nh = df_split["next_high_mnq"].to_numpy(dtype=np.float64)
    nl = df_split["next_low_mnq"].to_numpy(dtype=np.float64)
    nc = df_split["next_close_mnq"].to_numpy(dtype=np.float64)

    cw1 = np.full(n, np.nan)
    pw1 = np.full(n, np.nan)
    king = np.full(n, np.nan)
    charm = np.full(n, np.nan)
    vex = np.full(n, np.nan)
    flip = np.full(n, np.nan)
    em = np.full(n, np.nan)

    for i in range(n):
        ch = by_date.get(dates[i])
        if ch is None:
            continue
        res = compute_day_mnq_levels_w3(qqqs[i], spots[i], ratios[i], ratios_5d[i], ch, cfg)
        if res is None:
            continue
        cw1[i] = res["cw1"]
        pw1[i] = res["pw1"]
        king[i] = res["king"]
        charm[i] = res["charm"]
        vex[i] = res["vex"]
        flip[i] = res["flip"]
        em[i] = res["em"]

    rng = np.random.default_rng(seed)
    res_cw = perm_hold_test(cw1, spots, nh, nl, nc, "res", touch_pts, rng)
    res_pw = perm_hold_test(pw1, spots, nh, nl, nc, "sup", touch_pts, rng)
    res_walls = perm_combined_walls(cw1, pw1, spots, nh, nl, nc, touch_pts, rng)
    res_king = perm_hold_test(king, spots, nh, nl, nc, "king_pin", touch_pts, rng)
    # Also compute king close within 50 pts
    vk = ~np.isnan(king)
    res_king["close_50pt_rate"] = float(np.mean(np.abs(nc[vk] - king[vk]) <= 50.0)) if np.any(vk) else np.nan
    res_charm = perm_hold_test(charm, spots, nh, nl, nc, "dir", touch_pts, rng)
    res_vex = perm_hold_test(vex, spots, nh, nl, nc, "dir", touch_pts, rng)

    vf = ~np.isnan(flip)
    rng_pct = (nh - nl) / spots * 100.0
    rng_pts = nh - nl
    pos_g = vf & (spots >= flip)
    neg_g = vf & (spots < flip)
    n_pos, n_neg = int(np.sum(pos_g)), int(np.sum(neg_g))
    if n_pos >= 5 and n_neg >= 5:
        t_stat, p_val = stats.ttest_ind(rng_pct[neg_g], rng_pct[pos_g], equal_var=False)
        flip_res = {
            "n_pos": n_pos, "n_neg": n_neg,
            "pos_pct_mean": float(np.mean(rng_pct[pos_g])), "neg_pct_mean": float(np.mean(rng_pct[neg_g])),
            "pos_pct_med": float(np.median(rng_pct[pos_g])), "neg_pct_med": float(np.median(rng_pct[neg_g])),
            "pos_pts_mean": float(np.mean(rng_pts[pos_g])), "neg_pts_mean": float(np.mean(rng_pts[neg_g])),
            "pos_pts_med": float(np.median(rng_pts[pos_g])), "neg_pts_med": float(np.median(rng_pts[neg_g])),
            "ratio_pct": float(np.mean(rng_pct[neg_g]) / np.mean(rng_pct[pos_g])),
            "ratio_pts": float(np.mean(rng_pts[neg_g]) / np.mean(rng_pts[pos_g])),
            "t_stat": float(t_stat), "p": float(p_val),
        }
    else:
        flip_res = {"n_pos": n_pos, "n_neg": n_neg, "ratio_pct": np.nan, "p": np.nan}

    ve = ~np.isnan(em)
    em_close_in = float(np.mean(np.abs(nc[ve] - spots[ve]) <= em[ve])) if np.any(ve) else np.nan
    em_hl_in = float(np.mean((nh[ve] <= spots[ve] + em[ve]) & (nl[ve] >= spots[ve] - em[ve]))) if np.any(ve) else np.nan
    em_mean_pts = float(np.mean(em[ve])) if np.any(ve) else np.nan

    out = {
        "n_days": n,
        "cw1": res_cw,
        "pw1": res_pw,
        "walls": res_walls,
        "king": res_king,
        "charm": res_charm,
        "vex": res_vex,
        "flip": flip_res,
        "em": {"close_in": em_close_in, "hl_in": em_hl_in, "mean_pts": em_mean_pts},
    }
    if include_trader_stats:
        out["trader_stats"] = compute_practical_trader_stats(cw1, pw1, spots, nh, nl, nc, touch_pts=touch_pts, stop_pts=30.0)
    return out
