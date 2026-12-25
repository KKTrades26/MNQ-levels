"""Formula A5 GEX levels (QQQ-only), matching grok/gex-backtest.

Config is Formula A5 from formulas_registry.json:
  UnifiedCent50_Flip30_Exp14_Vanna2_K15_Vex7_MNQ

This module is numpy-only so the live levels job does not need scipy/pyarrow.
The math follows compute_day_mnq_levels_v4 in grok/gex-backtest/multiyear_engine.py
with the A5 config. Live engine/gex.py is not used for A5 walls.
"""
from __future__ import annotations

import math

import numpy as np

RATE = 0.04
CONTRACT = 100.0
MIN_GAP_MNQ = 125.0
N_WALLS = 2
A5_VERSION = "A5"
LIVE_VERSION = "gex-v2.0"

# Exact A5 config from grok/gex-backtest/formulas_registry.json
A5_CFG = dict(
    min_dte=1,
    max_dte=14,
    dte_weight="exp_decay_14",
    oi_mode="oi",
    wall_mode="net_gex",
    wall_cap_pct=0.05,
    king_cap_pct=0.05,
    mnq_bin=50.0,
    flip_mode="spot_sweep",
    charm_cap_pct="1em",
    vex_cap_pct="1em",
    charm_t_floor_days=2.0,
    em_mode="atm_iv_sqrt252",
    conv_mode="close_ratio",
    vanna_beta=2.0,
    wall_cap_spec="2.0em",
    flip_wide_grid=True,
    flip_unweighted=True,
    king_cap_spec="1.5em",
    vex_max_dte=7,
    centroid_mode="bin_centroid",
    flip_max_dte=30,
    aux_centroid=True,
)


def _dte_weights(D, mode):
    Df = D.astype(np.float64)
    if mode == "equal" or mode is None:
        return np.ones_like(Df)
    if mode.startswith("exp_decay_"):
        tau = float(mode.split("_")[-1])
        return np.exp(-Df / tau)
    return np.ones_like(Df)


def _bs_greeks(S, K, T, iv):
    sq = np.sqrt(T)
    denom = iv * sq
    d1 = (np.log(S / K) + (RATE + 0.5 * iv * iv) * T) / denom
    d2 = d1 - denom
    phi = np.exp(-0.5 * d1 * d1) / math.sqrt(2.0 * math.pi)
    gamma = phi / (S * denom)
    vanna = -phi * d2 / iv
    charm = -phi * (2.0 * RATE * T - d2 * denom) / (2.0 * T * denom) / 365.0
    return gamma, vanna, charm


def _resolve_dist(spec, spot_mnq, em_mnq):
    if spec is None:
        return None
    if isinstance(spec, str):
        if spec.endswith("em"):
            return float(spec[:-2]) * em_mnq
        if spec.endswith("pts"):
            return float(spec[:-3])
        return float(spec) * spot_mnq
    return float(spec) * spot_mnq


def _pick_walls(strikes, scores, biggest_first=True, min_gap=MIN_GAP_MNQ, n=N_WALLS):
    if len(strikes) == 0:
        return [np.nan] * n
    order = np.argsort(-scores if biggest_first else scores)
    chosen = []
    for idx in order:
        k = float(strikes[idx])
        if all(abs(k - c) >= min_gap for c in chosen):
            chosen.append(k)
            if len(chosen) == n:
                break
    while len(chosen) < n:
        chosen.append(np.nan)
    return chosen


def _atm_em(spot_qqq, K, D, IV, core_d):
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
    return spot_qqq * atm_iv * math.sqrt(1.0 / 252.0), atm_iv


def chain_from_live_opts(opts, min_dte=1, max_dte=45):
    """Convert the live Yahoo chain dicts into the A5 array chain.

    Live opts already have days/iv/oi. A5 uses calendar DTE (not the live
    hours-to-16:15 T) and the backtest IV window 0.05 < iv < 3.0.
    """
    rows = []
    for o in opts or []:
        try:
            dte = int(o["days"])
            iv = float(o["iv"])
            oi = float(o["oi"])
            strike = float(o["strike"])
        except (KeyError, TypeError, ValueError):
            continue
        if dte < min_dte or dte > max_dte:
            continue
        if not (0.05 < iv < 3.0) or oi <= 0 or strike <= 0:
            continue
        rows.append((strike, dte, 1 if o.get("call") else 0, iv, oi))
    if not rows:
        return None
    strike, dte, is_call, iv, oi = zip(*rows)
    n = len(rows)
    return {
        "strike": np.asarray(strike, dtype=np.float64),
        "dte": np.asarray(dte, dtype=np.int32),
        "is_call": np.asarray(is_call, dtype=np.int8),
        "is_monthly": np.zeros(n, dtype=np.int8),
        "iv": np.asarray(iv, dtype=np.float64),
        "oi": np.asarray(oi, dtype=np.float64),
        "mark": np.zeros(n, dtype=np.float64),
    }


def compute_a5_levels(spot_qqq, spot_mnq, opts, min_dte=None, ratio=None):
    """Return A5 MNQ levels from the live options chain and the same spots."""
    cfg = dict(A5_CFG)
    if min_dte is not None:
        cfg["min_dte"] = int(min_dte)
    if ratio is None:
        ratio = float(spot_mnq) / float(spot_qqq)
    ch = chain_from_live_opts(opts, min_dte=0, max_dte=45)
    if ch is None:
        return None
    return compute_day_mnq_levels_a5(float(spot_qqq), float(spot_mnq), float(ratio), ch, cfg)


def compute_day_mnq_levels_a5(spot_qqq, spot_mnq, ratio, ch, cfg=None):
    """A5 path of compute_day_mnq_levels_v4. Returns MNQ prices or None."""
    cfg = dict(A5_CFG if cfg is None else cfg)
    min_dte = cfg.get("min_dte", 1)
    max_dte = cfg.get("max_dte", 14)
    flip_max_dte = cfg.get("flip_max_dte", max_dte)
    charm_max_dte = cfg.get("charm_max_dte", max_dte)
    vex_max_dte = cfg.get("vex_max_dte", max_dte)
    king_max_dte = cfg.get("king_max_dte", max_dte)
    load_max_dte = max(max_dte, flip_max_dte, charm_max_dte, vex_max_dte, king_max_dte)

    dte = ch["dte"]
    base_mask = (dte >= min_dte) & (dte <= load_max_dte)
    if not np.any(base_mask):
        return None

    K = ch["strike"][base_mask]
    D = dte[base_mask]
    is_call = ch["is_call"][base_mask]
    IV = ch["iv"][base_mask]
    W_oi = ch["oi"][base_mask]
    T = np.maximum(D.astype(np.float64), 0.5) / 365.0

    ew = _dte_weights(D, cfg.get("dte_weight", "equal"))
    core_d = D <= max_dte
    if not np.any(core_d):
        core_d = np.ones_like(D, dtype=bool)

    em_qqq, atm_iv = _atm_em(spot_qqq, K, D, IV, core_d)
    em_mnq = em_qqq * ratio

    gam, van, chm = _bs_greeks(spot_qqq, K, T, IV)
    charm_t_floor = cfg.get("charm_t_floor_days", 2.0)
    if charm_t_floor is not None:
        T_ch = np.maximum(D.astype(np.float64), float(charm_t_floor)) / 365.0
        _, _, chm = _bs_greeks(spot_qqq, K, T_ch, IV)

    sign = np.where(is_call == 1, 1.0, -1.0)
    gex_unit = sign * gam * W_oi * CONTRACT * spot_qqq * spot_qqq * 0.01
    vex_unit = sign * van * W_oi * CONTRACT * spot_qqq * 0.01
    vex_raw_unit = vex_unit
    chm_unit = sign * chm * W_oi * CONTRACT * spot_qqq

    K_mnq = K * ratio
    mnq_bin = float(cfg.get("mnq_bin", 50.0))
    K_agg = np.round(K_mnq / mnq_bin) * mnq_bin
    uniq_k, inv = np.unique(K_agg, return_inverse=True)
    n_k = len(uniq_k)

    flip_mnq = np.nan
    flip_grid_pts = 151
    k_lo, k_hi = 0.70, 1.30
    flip_dmask = D <= flip_max_dte
    fmask = flip_dmask & (K >= spot_qqq * k_lo) & (K <= spot_qqq * k_hi)
    if not np.any(fmask):
        fmask = flip_dmask
    if np.any(fmask):
        Kf = K[fmask]
        IVf = IV[fmask]
        Tf = T[fmask]
        sign_f = sign[fmask]
        fw = np.ones_like(Tf)  # A5 flip_unweighted
        Wf_base = sign_f * W_oi[fmask] * fw * CONTRACT * 0.01
        grid = spot_qqq * np.linspace(0.85, 1.15, flip_grid_pts)
        S_col = grid[:, None]
        sqT = np.sqrt(Tf)[None, :]
        IV_grid = IVf[None, :]
        den_f = IV_grid * sqT
        d1_f = (np.log(S_col / Kf[None, :]) + (RATE + 0.5 * IV_grid ** 2) * Tf[None, :]) / den_f
        phi_f = np.exp(-0.5 * d1_f * d1_f) / math.sqrt(2.0 * math.pi)
        tot_g = np.sum((phi_f * S_col / den_f) * Wf_base[None, :], axis=1)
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
            flip_mnq = float(flip_qqq * ratio)

    vanna_beta = float(cfg.get("vanna_beta", 2.0))
    flow_c = (gex_unit + vanna_beta * vex_unit) * ew
    cw_mask = D <= max_dte
    pw_mask = D <= max_dte
    king_dmask = D <= king_max_dte

    s_flow_cw = np.bincount(inv, weights=np.where(cw_mask, flow_c, 0.0), minlength=n_k)
    s_flow_pw = np.bincount(inv, weights=np.where(pw_mask, flow_c, 0.0), minlength=n_k)
    s_flow = np.bincount(inv, weights=np.where(king_dmask, flow_c, 0.0), minlength=n_k)

    wall_cap_pts = _resolve_dist(cfg.get("wall_cap_spec", "2.0em"), spot_mnq, em_mnq)
    above_mask = uniq_k >= spot_mnq
    below_mask = uniq_k <= spot_mnq
    if wall_cap_pts is not None:
        above_mask = above_mask & (uniq_k <= spot_mnq + wall_cap_pts)
        below_mask = below_mask & (uniq_k >= spot_mnq - wall_cap_pts)
    if not np.any(above_mask):
        above_mask = uniq_k >= spot_mnq
    if not np.any(below_mask):
        below_mask = uniq_k <= spot_mnq
    if not np.any(above_mask):
        above_mask = np.ones(n_k, dtype=bool)
    if not np.any(below_mask):
        below_mask = np.ones(n_k, dtype=bool)

    cw = _pick_walls(uniq_k[above_mask], s_flow_cw[above_mask], biggest_first=True)
    pw = _pick_walls(uniq_k[below_mask], s_flow_pw[below_mask], biggest_first=False)

    half_w = 0.5 * mnq_bin

    def _snap_cent(val, mask_c, weights_c, hw):
        if val is None or (isinstance(val, float) and np.isnan(val)):
            return val
        m_sub = mask_c & (K_mnq >= val - hw) & (K_mnq <= val + hw)
        w_sub = np.maximum(weights_c[m_sub], 0.0)
        sw = float(np.sum(w_sub))
        if sw <= 0:
            return val
        return float(np.sum(K_mnq[m_sub] * w_sub) / sw)

    cw[0] = _snap_cent(cw[0], cw_mask, flow_c, half_w)
    pw[0] = _snap_cent(pw[0], pw_mask, -flow_c, half_w)

    king_cap_pts = _resolve_dist(cfg.get("king_cap_spec", "1.5em"), spot_mnq, em_mnq)
    if king_cap_pts is not None:
        km = np.abs(uniq_k - spot_mnq) <= king_cap_pts
        if not np.any(km):
            km = np.ones(n_k, dtype=bool)
    else:
        km = np.ones(n_k, dtype=bool)
    king = float(uniq_k[km][np.argmax(np.abs(s_flow[km]))])

    ew_chm = ew
    ew_vex = ew
    vex_for_lvl = vex_raw_unit
    s_charm = np.bincount(inv, weights=np.where(D <= charm_max_dte, chm_unit * ew_chm, 0.0), minlength=n_k)
    s_vex = np.bincount(inv, weights=np.where(D <= vex_max_dte, vex_for_lvl * ew_vex, 0.0), minlength=n_k)

    def pick_greek_lvl(arr, cap_spec):
        cap_pts = _resolve_dist(cap_spec, spot_mnq, em_mnq)
        m = (np.abs(uniq_k - spot_mnq) <= cap_pts) if cap_pts is not None else np.ones(n_k, dtype=bool)
        if not np.any(m):
            m = np.ones(n_k, dtype=bool)
        return float(uniq_k[m][np.argmax(np.abs(arr[m]))])

    charm_lvl = pick_greek_lvl(s_charm, cfg.get("charm_cap_pct", "1em"))
    vex_lvl = pick_greek_lvl(s_vex, cfg.get("vex_cap_pct", "1em"))
    if cfg.get("aux_centroid", False) and mnq_bin and mnq_bin > 0:
        hw_aux = 0.5 * mnq_bin
        king = _snap_cent(king, king_dmask, np.abs(flow_c), hw_aux)
        charm_lvl = _snap_cent(charm_lvl, D <= charm_max_dte, np.abs(chm_unit * ew_chm), hw_aux)
        vex_lvl = _snap_cent(vex_lvl, D <= vex_max_dte, np.abs(vex_for_lvl * ew_vex), hw_aux)

    def _num(v):
        if v is None:
            return None
        try:
            x = float(v)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(x):
            return None
        return round(x, 2)

    return {
        "cw1": _num(cw[0]),
        "cw2": _num(cw[1]),
        "pw1": _num(pw[0]),
        "pw2": _num(pw[1]),
        "king": _num(king),
        "charm": _num(charm_lvl),
        "vex": _num(vex_lvl),
        "flip": _num(flip_mnq),
        "em": _num(em_mnq),
        "atm_iv": round(float(atm_iv), 6),
        "min_dte": int(min_dte),
    }
