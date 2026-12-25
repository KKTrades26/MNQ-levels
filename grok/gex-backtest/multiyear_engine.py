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
    REPO_BASELINE_CFG,
    FORMULA_A1_CFG,
    load_yf_json,
    is_third_friday_opex,
    pick_walls_arr,
    map_qqq_to_mnq,
    _resolve_dist,
    _resolve_min_dist,
    perm_hold_test,
    perm_combined_walls,
)
from wave3_engine import FORMULA_A2_CFG, compute_practical_trader_stats

FORMULA_A3_CFG = dict(
    min_dte=1, max_dte=14, dte_weight="exp_decay_14", oi_mode="oi",
    wall_mode="net_gex", wall_cap_pct=0.05, king_cap_pct=0.05,
    mnq_bin=50.0, flip_mode="spot_sweep",
    charm_cap_pct="1em", vex_cap_pct="1em", charm_t_floor_days=2.0,
    em_mode="atm_iv_sqrt252", conv_mode="close_ratio",
    vanna_beta=2.0, wall_cap_spec="2.0em", flip_wide_grid=True,
    flip_unweighted=True, king_cap_spec="1.5em", vex_max_dte=7,
)


def resolve_data_dir(data_dir=None):
    """Data folder resolution: explicit arg > $MNQ_DATA_DIR > ./data (cwd) > <this folder>/data."""
    import os
    if data_dir:
        return str(data_dir)
    env = os.environ.get("MNQ_DATA_DIR")
    if env:
        return env
    if os.path.isdir(os.path.join(os.getcwd(), "data")):
        return os.path.join(os.getcwd(), "data")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def load_7yr_mnq_data(years=(2019, 2020, 2021, 2022, 2023, 2024, 2025), max_dte_keep=45, data_dir=None, chain_shift=0):
    """chain_shift=0: levels for row T use the option chain dated T (EOD T) and are scored on session T+1.
    chain_shift=k>0: row T uses the chain dated k trading rows earlier (staleness test).
    chain_shift=-1: row T uses the chain dated T+1 (DELIBERATE look-ahead, diagnostic only)."""
    import os
    dd = resolve_data_dir(data_dir)
    mnq = load_yf_json(os.path.join(dd, "mnq_f_2018_2025.json"))
    nq = load_yf_json(os.path.join(dd, "nq_f_2018_2025.json"))
    # MNQ launched May 2019; NQ=F has identical index price and fills Jan-May 2019 + any missing MNQ dates
    fut = mnq.set_index("date").combine_first(nq.set_index("date")).reset_index().sort_values("date")

    und = pd.read_parquet(os.path.join(dd, "qqq_underlying.parquet"))
    und["date"] = pd.to_datetime(und["date"]).dt.normalize()
    y0, y1 = min(years), max(years)
    und = und[(und["date"] >= f"{y0}-01-01") & (und["date"] <= f"{y1}-12-31")].sort_values("date").reset_index(drop=True)

    df = und.merge(fut, on="date", suffixes=("_qqq", "_mnq"), how="inner").sort_values("date").reset_index(drop=True)
    df["ratio"] = df["close_mnq"] / df["close_qqq"]
    df["ratio_5d"] = df["ratio"].rolling(5, min_periods=1).mean()

    df["next_date"] = df["date"].shift(-1)
    df["next_open_mnq"] = df["open_mnq"].shift(-1)
    df["next_high_mnq"] = df["high_mnq"].shift(-1)
    df["next_low_mnq"] = df["low_mnq"].shift(-1)
    df["next_close_mnq"] = df["close_mnq"].shift(-1)
    df["next_ratio"] = df["ratio"].shift(-1)
    df["ratio_jump"] = (df["next_ratio"] / df["ratio"] - 1.0).abs()
    df["year"] = df["date"].dt.year

    df = df.dropna(subset=["next_close_mnq"]).reset_index(drop=True)
    df["is_roll_seam"] = df["ratio_jump"] > 0.01

    by_date = {}
    total_rows = 0
    for yr in years:
        opt = pd.read_parquet(
            os.path.join(dd, f"qqq_options_{yr}.parquet"),
            columns=["date", "expiration", "strike", "type", "implied_volatility", "open_interest", "mark"],
        )
        total_rows += len(opt)
        opt["date"] = pd.to_datetime(opt["date"]).dt.normalize()
        opt["expiration"] = pd.to_datetime(opt["expiration"]).dt.normalize()
        opt["dte"] = (opt["expiration"] - opt["date"]).dt.days
        # Pre-filter to valid options within max_dte_keep for fast repeated sweeps
        m = (opt["dte"] >= 0) & (opt["dte"] <= max_dte_keep) & (opt["implied_volatility"] > 0.05) & (opt["implied_volatility"] < 3.0) & (opt["open_interest"] > 0)
        opt = opt.loc[m].copy()
        opt["is_call"] = (opt["type"] == "call").astype(np.int8)
        opt["is_monthly"] = is_third_friday_opex(opt["expiration"])
        for dt, g in opt.groupby("date", sort=True):
            by_date[dt] = {
                "strike": g["strike"].to_numpy(dtype=np.float64),
                "dte": g["dte"].to_numpy(dtype=np.int32),
                "is_call": g["is_call"].to_numpy(dtype=np.int8),
                "is_monthly": g["is_monthly"].to_numpy(dtype=np.int8),
                "iv": g["implied_volatility"].to_numpy(dtype=np.float64),
                "oi": g["open_interest"].to_numpy(dtype=np.float64),
                "mark": g["mark"].to_numpy(dtype=np.float64),
            }

    if chain_shift != 0:
        all_dates = df["date"].to_list()
        shifted = {}
        for i, dt in enumerate(all_dates):
            j = i - chain_shift
            if 0 <= j < len(all_dates) and all_dates[j] in by_date:
                src = all_dates[j]
                ch = dict(by_date[src])
                # DTE must be measured from the row date T, as a live user would on date T
                import numpy as _np
                delta = (dt - src).days
                ch["dte"] = (ch["dte"] - delta).astype(_np.int32)
                shifted[dt] = ch
        by_date = shifted

    return df, by_date, total_rows


def bs_greeks_full(S, K, T, iv, is_call=None, need_higher=False):
    sq = np.sqrt(T)
    denom = iv * sq
    d1 = (np.log(S / K) + (RATE + 0.5 * iv * iv) * T) / denom
    d2 = d1 - denom
    phi = np.exp(-0.5 * d1 * d1) / math.sqrt(2.0 * math.pi)
    gamma = phi / (S * denom)
    vanna = -phi * d2 / iv
    charm = -phi * (2.0 * RATE * T - d2 * denom) / (2.0 * T * denom) / 365.0
    if not need_higher:
        if is_call is not None:
            nd1 = ndtr(d1)
            abs_delta = np.where(is_call == 1, nd1, 1.0 - nd1)
            return gamma, vanna, charm, abs_delta
        return gamma, vanna, charm
    # Higher-order Greeks: Speed = dGamma/dS, Zomma = dGamma/dSigma
    speed = -(gamma / S) * (d1 / denom + 1.0)
    zomma = gamma * (d1 * d2 - 1.0) / iv
    if is_call is not None:
        nd1 = ndtr(d1)
        abs_delta = np.where(is_call == 1, nd1, 1.0 - nd1)
        return gamma, vanna, charm, abs_delta, speed, zomma
    return gamma, vanna, charm, speed, zomma


def _dte_weights(D, mode):
    Df = D.astype(np.float64)
    if mode == "equal" or mode is None:
        return np.ones_like(Df)
    if mode == "inv_sqrt":
        return 1.0 / np.sqrt(np.maximum(Df, 1.0))
    if mode.startswith("exp_decay_"):
        tau = float(mode.split("_")[-1])
        return np.exp(-Df / tau)
    if mode.startswith("inv_plus_"):
        c = float(mode.split("_")[-1])
        return (1.0 + c) / (Df + c)
    if mode.startswith("pow_"):
        p = float(mode.split("_")[-1])
        return np.power(np.maximum(Df, 1.0), -p)
    return np.ones_like(Df)


def _compute_em_and_iv_qqq(spot_qqq, K, D, IV, mark, is_call, oi, core_d, em_mode):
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
        return default_em, atm_iv
    if em_mode.startswith("atm_iv_scale_"):
        sc = float(em_mode.split("_")[-1])
        return default_em * sc, atm_iv
    if em_mode == "iv_1_7_avg":
        m = (D >= 1) & (D <= 7)
        if np.any(m):
            ivs = []
            for dval in np.unique(D[m]):
                dm = m & (D == dval)
                dk = K[dm]
                ak = dk[np.argmin(np.abs(dk - spot_qqq))]
                ivs.append(float(np.mean(IV[dm][dk == ak])))
            if ivs:
                v = float(np.mean(ivs))
                return spot_qqq * v * math.sqrt(1.0 / 252.0), v
        return default_em, atm_iv
    if em_mode == "var_1_7_w":
        m = (D >= 1) & (D <= 7)
        if np.any(m):
            vs, ws = [], []
            for dval in np.unique(D[m]):
                dm = m & (D == dval)
                dk = K[dm]
                ak = dk[np.argmin(np.abs(dk - spot_qqq))]
                iv_d = float(np.mean(IV[dm][dk == ak]))
                vs.append(iv_d * iv_d)
                ws.append(1.0 / float(dval))
            if vs:
                v = math.sqrt(float(np.average(vs, weights=ws)))
                return spot_qqq * v * math.sqrt(1.0 / 252.0), v
        return default_em, atm_iv
    if em_mode == "iv_1_14_w":
        m = (D >= 1) & (D <= 14)
        if np.any(m):
            vs, ws = [], []
            for dval in np.unique(D[m]):
                dm = m & (D == dval)
                dk = K[dm]
                ak = dk[np.argmin(np.abs(dk - spot_qqq))]
                iv_d = float(np.mean(IV[dm][dk == ak]))
                vs.append(iv_d * iv_d)
                ws.append(math.exp(-float(dval) / 7.0))
            if vs:
                v = math.sqrt(float(np.average(vs, weights=ws)))
                return spot_qqq * v * math.sqrt(1.0 / 252.0), v
        return default_em, atm_iv
    if em_mode == "straddle_085":
        near_mark = mark[near_mask]
        near_ic = is_call[near_mask]
        c_sel = atm_sel & (near_ic == 1)
        p_sel = atm_sel & (near_ic == 0)
        if np.any(c_sel) and np.any(p_sel):
            straddle = float(np.mean(near_mark[c_sel]) + np.mean(near_mark[p_sel]))
            if straddle > 0:
                tdays = max(1.0, float(dmin) * (252.0 / 365.0))
                return 0.85 * straddle / math.sqrt(tdays), atm_iv
        return default_em, atm_iv
    return default_em, atm_iv


def _estimate_skew_slope(spot_qqq, K, D, IV, core_d):
    # Estimate local IV skew slope: (IV(0.95*S) - IV(1.05*S)) / 0.10
    # Uses front expiries within 3-21 DTE (or core_d fallback) so 5% OTM strikes have clean IV
    m = core_d & (D >= 3)
    if np.sum(m) < 10:
        m = core_d
    Km, IVm = K[m], IV[m]
    if len(Km) < 4:
        return 0.35
    k95 = 0.95 * spot_qqq
    k105 = 1.05 * spot_qqq
    # Nearest strikes to 95% and 105%
    d95 = np.abs(Km - k95)
    d105 = np.abs(Km - k105)
    m95 = d95 <= np.min(d95) + 0.005 * spot_qqq
    m105 = d105 <= np.min(d105) + 0.005 * spot_qqq
    iv95 = float(np.median(IVm[m95]))
    iv105 = float(np.median(IVm[m105]))
    slope = (iv95 - iv105) / 0.10
    return float(np.clip(slope, 0.05, 2.0))


def _resolve_bin_size(cfg, spot_mnq, em_mnq):
    bin_mode = cfg.get("bin_mode", "fixed")
    if bin_mode == "fixed":
        return float(cfg.get("mnq_bin", 50.0))
    if bin_mode == "pct_spot":
        pct = float(cfg.get("bin_pct", 0.0025))
        step = float(cfg.get("bin_round_step", 5.0))
        raw = spot_mnq * pct
        return max(step, round(raw / step) * step)
    if bin_mode == "pct_em":
        frac = float(cfg.get("bin_em_frac", 0.25))
        step = float(cfg.get("bin_round_step", 5.0))
        raw = em_mnq * frac
        return max(step, round(raw / step) * step)
    return float(cfg.get("mnq_bin", 50.0))


def _cluster_energy(uniq_k, arr, step, w_side=0.25):
    if len(uniq_k) == 0:
        return arr
    lookup = dict(zip(np.round(uniq_k, 4).tolist(), arr.tolist()))
    w_mid = 1.0 - 2.0 * w_side
    out = np.empty_like(arr)
    for i, k in enumerate(uniq_k):
        kr = round(float(k), 4)
        km = round(float(k - step), 4)
        kp = round(float(k + step), 4)
        out[i] = w_side * lookup.get(km, 0.0) + w_mid * lookup.get(kr, 0.0) + w_side * lookup.get(kp, 0.0)
    return out


def compute_day_mnq_levels_v4(spot_qqq, spot_mnq, ratio, ratio_5d, ch, cfg):
    min_dte = cfg.get("min_dte", 1)
    max_dte = cfg.get("max_dte", 14)
    pw_max_dte = cfg.get("pw_max_dte", max_dte)
    cw_max_dte = cfg.get("cw_max_dte", max_dte)
    flip_max_dte = cfg.get("flip_max_dte", max_dte)
    charm_max_dte = cfg.get("charm_max_dte", max_dte)
    vex_max_dte = cfg.get("vex_max_dte", max_dte)
    king_max_dte = cfg.get("king_max_dte", max_dte)
    load_max_dte = max(max_dte, pw_max_dte, cw_max_dte, flip_max_dte, charm_max_dte, vex_max_dte, king_max_dte)

    dte = ch["dte"]
    base_mask = (dte >= min_dte) & (dte <= load_max_dte)
    if not np.any(base_mask):
        return None

    K = ch["strike"][base_mask]
    D = dte[base_mask]
    is_call = ch["is_call"][base_mask]
    is_mon = ch["is_monthly"][base_mask]
    IV = ch["iv"][base_mask]
    W_oi = ch["oi"][base_mask]
    mark = ch["mark"][base_mask]

    T = np.maximum(D.astype(np.float64), 0.5) / 365.0

    ew = _dte_weights(D, cfg.get("dte_weight", "equal"))
    ew_cw = _dte_weights(D, cfg["dte_weight_cw"]) if "dte_weight_cw" in cfg else ew
    ew_pw = _dte_weights(D, cfg["dte_weight_pw"]) if "dte_weight_pw" in cfg else ew

    opex_mult = float(cfg.get("monthly_opex_mult", 1.0))
    if opex_mult != 1.0:
        om = np.where(is_mon == 1, opex_mult, 1.0)
        ew = ew * om
        ew_cw = ew_cw * om
        ew_pw = ew_pw * om

    core_d = D <= max_dte
    if not np.any(core_d):
        core_d = np.ones_like(D, dtype=bool)

    em_mode = cfg.get("em_mode", "atm_iv_sqrt252")
    em_qqq, atm_iv = _compute_em_and_iv_qqq(spot_qqq, K, D, IV, mark, is_call, W_oi, core_d, em_mode)
    conv_mode = cfg.get("conv_mode", "close_ratio")
    em_mult = ratio_5d if conv_mode in ("ratio_5d", "additive_5d") else (40.0 if conv_mode == "additive_40x" else ratio)
    em_mnq = em_qqq * em_mult

    # Optional skew slope estimation (only when needed)
    vanna_scale_mode = cfg.get("vanna_scale_mode", "const")
    flip_skew_mode = cfg.get("flip_skew_mode", "none")
    need_skew = (vanna_scale_mode in ("skew_slope", "skew_norm")) or (flip_skew_mode == "additive_skew")
    skew_slope = _estimate_skew_slope(spot_qqq, K, D, IV, core_d) if need_skew else 0.35

    # Greeks
    speed_beta = float(cfg.get("speed_beta", 0.0))
    zomma_beta = float(cfg.get("zomma_beta", 0.0))
    need_higher = (speed_beta != 0.0) or (zomma_beta != 0.0)
    otm_only = cfg.get("otm_only", False)
    delta_band = cfg.get("delta_band", None)
    need_delta = (delta_band is not None)

    if need_higher:
        if need_delta:
            gam, van, chm, abs_delta, spd, zom = bs_greeks_full(spot_qqq, K, T, IV, is_call=is_call, need_higher=True)
        else:
            gam, van, chm, spd, zom = bs_greeks_full(spot_qqq, K, T, IV, is_call=None, need_higher=True)
    else:
        if need_delta:
            gam, van, chm, abs_delta = bs_greeks_full(spot_qqq, K, T, IV, is_call=is_call, need_higher=False)
        else:
            gam, van, chm = bs_greeks_full(spot_qqq, K, T, IV, is_call=None, need_higher=False)

    charm_t_floor = cfg.get("charm_t_floor_days", 2.0)
    if charm_t_floor is not None:
        T_ch = np.maximum(D.astype(np.float64), float(charm_t_floor)) / 365.0
        _, _, chm = bs_greeks_full(spot_qqq, K, T_ch, IV, is_call=None, need_higher=False)

    # Optional log-vol Vanna (vanna * IV = -phi(d1) * d2, invariant to vol regime!)
    if vanna_scale_mode == "log_vol":
        # Normalized by 0.20 so beta scale stays comparable to const beta (~2.0)
        van_eff = van * (IV / 0.20)
    elif vanna_scale_mode == "atm_iv":
        van_eff = van * (atm_iv / 0.20)
    elif vanna_scale_mode == "inv_atm_iv":
        van_eff = van * (0.20 / max(atm_iv, 0.08))
    elif vanna_scale_mode == "skew_slope":
        van_eff = van * (skew_slope / 0.35)
    elif vanna_scale_mode == "log_vol_skew":
        van_eff = van * (IV / 0.20) * (skew_slope / 0.35)
    else:
        van_eff = van

    put_mult = float(cfg.get("put_mult", 1.0))
    sign = np.where(is_call == 1, 1.0, -put_mult)

    gex_unit = sign * gam * W_oi * CONTRACT * spot_qqq * spot_qqq * 0.01
    vex_unit = sign * van_eff * W_oi * CONTRACT * spot_qqq * 0.01
    vex_raw_unit = sign * van * W_oi * CONTRACT * spot_qqq * 0.01
    chm_unit = sign * chm * W_oi * CONTRACT * spot_qqq

    if need_higher:
        # Speed per 1% spot move in GEX units: sign * speed * OI * 100 * S^3 * 0.01^2
        spd_unit = sign * spd * W_oi * CONTRACT * (spot_qqq ** 3) * 0.0001
        # Zomma per 1% IV move in GEX units: sign * zomma * OI * 100 * S^2 * 0.01^2
        zom_unit = sign * zom * W_oi * CONTRACT * (spot_qqq ** 2) * 0.0001
    else:
        spd_unit = 0.0
        zom_unit = 0.0

    # Optional OTM / delta filter for walls
    pos_mask = np.ones_like(K, dtype=bool)
    if otm_only:
        pos_mask = pos_mask & (((is_call == 1) & (K >= spot_qqq)) | ((is_call == 0) & (K <= spot_qqq)))
    if delta_band is not None:
        pos_mask = pos_mask & (abs_delta >= delta_band[0]) & (abs_delta <= delta_band[1])

    # Project strikes to MNQ space
    K_mnq = map_qqq_to_mnq(K, spot_qqq, spot_mnq, ratio, ratio_5d, conv_mode)
    qqq_bin = float(cfg.get("qqq_bin", 0.0))
    mnq_bin = _resolve_bin_size(cfg, spot_mnq, em_mnq)
    if qqq_bin > 0.0:
        K_q_agg = np.round(K / qqq_bin) * qqq_bin
        K_agg = map_qqq_to_mnq(K_q_agg, spot_qqq, spot_mnq, ratio, ratio_5d, conv_mode)
        mnq_bin = qqq_bin * ratio
    elif mnq_bin and mnq_bin > 0:
        K_agg = np.round(K_mnq / mnq_bin) * mnq_bin
    else:
        K_agg = K_mnq

    uniq_k, inv = np.unique(K_agg, return_inverse=True)
    n_k = len(uniq_k)

    # 1. Gamma Flip FIRST (supports skew-aware spot-sweep!)
    flip_mode = cfg.get("flip_mode", "spot_sweep")
    flip_wide = cfg.get("flip_wide_grid", True)
    flip_vanna_w = float(cfg.get("flip_vanna_w", 0.0))
    flip_grid_pts = int(cfg.get("flip_grid_pts", 151 if flip_wide else 81))
    flip_skew_eta = float(cfg.get("flip_skew_eta", 0.0))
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
        if cfg.get("flip_unweighted", False):
            fw = np.ones_like(Tf)
        elif "flip_dte_weight" in cfg:
            fw = _dte_weights(D[fmask], cfg["flip_dte_weight"])
        else:
            fw = ew[fmask]
        Wf_base = sign_f * W_oi[fmask] * fw * CONTRACT * 0.01

        grid = spot_qqq * (np.linspace(0.85, 1.15, flip_grid_pts) if flip_wide else np.linspace(0.92, 1.08, flip_grid_pts))
        S_col = grid[:, None]
        sqT = np.sqrt(Tf)[None, :]

        if flip_skew_mode == "power_law" and flip_skew_eta != 0.0:
            # Sticky-delta spot-vol elasticity: sigma(S') = clip(sigma0 * (S'/S)^(-eta), 0.05, 3.0)
            vol_mult = np.power(S_col / spot_qqq, -flip_skew_eta)
            IV_grid = np.clip(IVf[None, :] * vol_mult, 0.05, 3.0)
        elif flip_skew_mode == "additive_skew" and flip_skew_eta != 0.0:
            # Additive skew shift along chain's live skew slope
            d_iv = -flip_skew_eta * skew_slope * np.log(S_col / spot_qqq)
            IV_grid = np.clip(IVf[None, :] + d_iv, 0.05, 3.0)
        else:
            IV_grid = IVf[None, :]

        den_f = IV_grid * sqT
        d1_f = (np.log(S_col / Kf[None, :]) + (RATE + 0.5 * IV_grid ** 2) * Tf[None, :]) / den_f
        phi_f = np.exp(-0.5 * d1_f * d1_f) / math.sqrt(2.0 * math.pi)
        tot_g = np.sum((phi_f * S_col / den_f) * Wf_base[None, :], axis=1)
        if flip_vanna_w != 0.0:
            d2_f = d1_f - den_f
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

    # 2. Profiles by strike bin
    reg_vb = cfg.get("regime_vanna_betas", None)
    if reg_vb is not None and not np.isnan(flip_mnq):
        vanna_beta = float(reg_vb[0] if spot_mnq >= flip_mnq else reg_vb[1])
    else:
        vanna_beta = float(cfg.get("vanna_beta", 2.0))
    vanna_beta_cw = float(cfg.get("vanna_beta_cw", vanna_beta))
    vanna_beta_pw = float(cfg.get("vanna_beta_pw", vanna_beta))
    charm_beta = float(cfg.get("charm_beta", 0.0))

    flow_cw_c = (gex_unit + vanna_beta_cw * vex_unit + charm_beta * chm_unit + speed_beta * spd_unit + zomma_beta * zom_unit) * ew_cw
    flow_pw_c = (gex_unit + vanna_beta_pw * vex_unit + charm_beta * chm_unit + speed_beta * spd_unit + zomma_beta * zom_unit) * ew_pw
    flow_core_c = (gex_unit + vanna_beta * vex_unit + charm_beta * chm_unit + speed_beta * spd_unit + zomma_beta * zom_unit) * ew

    cw_mask = pos_mask & (D <= cw_max_dte)
    pw_mask = pos_mask & (D <= pw_max_dte)
    king_dmask = (D <= king_max_dte)

    s_flow_cw = np.bincount(inv, weights=np.where(cw_mask, flow_cw_c, 0.0), minlength=n_k)
    s_flow_pw = np.bincount(inv, weights=np.where(pw_mask, flow_pw_c, 0.0), minlength=n_k)
    s_flow = np.bincount(inv, weights=np.where(king_dmask, flow_core_c, 0.0), minlength=n_k)

    wall_mode = cfg.get("wall_mode", "net_gex")
    if wall_mode == "call_put_only":
        s_call = np.bincount(inv, weights=np.where(cw_mask & (is_call == 1), gex_unit * ew_cw, 0.0), minlength=n_k)
        s_put = np.bincount(inv, weights=np.where(pw_mask & (is_call == 0), gex_unit * ew_pw, 0.0), minlength=n_k)

    # Optional continuous Gaussian KDE (zero bin-edge aliasing!) or cluster smoothing
    kde_sigma = float(cfg.get("kde_sigma", 0.0))
    cluster_w = float(cfg.get("cluster_side_w", 0.0))
    if kde_sigma > 0.0 and n_k > 1:
        diff = uniq_k[:, None] - uniq_k[None, :]
        W_kde = np.exp(-0.5 * (diff / kde_sigma) ** 2)
        s_sel_cw = W_kde @ s_flow_cw
        s_sel_pw = W_kde @ s_flow_pw
    elif cluster_w > 0.0 and mnq_bin and mnq_bin > 0:
        s_sel_cw = _cluster_energy(uniq_k, s_flow_cw, mnq_bin, w_side=cluster_w)
        s_sel_pw = _cluster_energy(uniq_k, s_flow_pw, mnq_bin, w_side=cluster_w)
    else:
        s_sel_cw = s_flow_cw
        s_sel_pw = s_flow_pw

    # Regime-aware wall cap
    regime_caps = cfg.get("regime_wall_caps", None)
    if regime_caps is not None and not np.isnan(flip_mnq):
        wall_cap_spec = regime_caps[0] if spot_mnq >= flip_mnq else regime_caps[1]
    else:
        wall_cap_spec = cfg.get("wall_cap_spec", cfg.get("wall_cap_pct", 0.05))

    cw_cap_spec = cfg.get("cw_cap_spec", wall_cap_spec)
    pw_cap_spec = cfg.get("pw_cap_spec", wall_cap_spec)
    cw_cap_pts = _resolve_dist(cw_cap_spec, spot_mnq, em_mnq)
    pw_cap_pts = _resolve_dist(pw_cap_spec, spot_mnq, em_mnq)

    cw_min_dist = _resolve_min_dist(cfg.get("cw_min_dist", cfg.get("wall_min_dist", None)), em_mnq)
    pw_min_dist = _resolve_min_dist(cfg.get("pw_min_dist", cfg.get("wall_min_dist", None)), em_mnq)

    above_mask = uniq_k >= (spot_mnq + cw_min_dist)
    below_mask = uniq_k <= (spot_mnq - pw_min_dist)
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
        cw = pick_walls_arr(uniq_k[above_mask], s_sel_cw[above_mask], biggest_first=True)
        pw = pick_walls_arr(uniq_k[below_mask], s_sel_pw[below_mask], biggest_first=False)

    # Optional centroid snapping inside winning bin (or 3-bin cluster)
    centroid_mode = cfg.get("centroid_mode", None)
    cent_power = float(cfg.get("centroid_power", 1.0))
    cent_round = float(cfg.get("centroid_round_step", 0.0))
    def _snap_cent(val, mask_c, weights_c, hw):
        if np.isnan(val):
            return val
        m_sub = mask_c & (K_mnq >= val - hw) & (K_mnq <= val + hw)
        w_sub = np.maximum(weights_c[m_sub], 0.0)
        if cent_power != 1.0:
            w_sub = np.power(w_sub, cent_power)
        sw = float(np.sum(w_sub))
        if sw <= 0:
            return val
        out_v = float(np.sum(K_mnq[m_sub] * w_sub) / sw)
        if cent_round > 0:
            out_v = round(out_v / cent_round) * cent_round
        return out_v

    if centroid_mode in ("bin_centroid", "cluster_centroid", "local_centroid"):
        half_w = float(cfg.get("centroid_half_w", (0.5 * mnq_bin) if centroid_mode == "bin_centroid" else (1.5 * mnq_bin)))
        cw[0] = _snap_cent(cw[0], cw_mask, flow_cw_c, half_w)
        pw[0] = _snap_cent(pw[0], pw_mask, -flow_pw_c, half_w)

    # 3. King Pin
    king_cap_spec = cfg.get("king_cap_spec", cfg.get("king_cap_pct", 0.05))
    king_cap_pts = _resolve_dist(king_cap_spec, spot_mnq, em_mnq)
    if king_cap_pts is not None:
        km = np.abs(uniq_k - spot_mnq) <= king_cap_pts
        if not np.any(km):
            km = np.ones(n_k, dtype=bool)
    else:
        km = np.ones(n_k, dtype=bool)

    king_mode = cfg.get("king_mode", "abs_flow")
    if "king_dte_weight" in cfg:
        ew_k = _dte_weights(D, cfg["king_dte_weight"])
        s_flow_k = np.bincount(inv, weights=np.where(king_dmask, (gex_unit + vanna_beta * vex_unit) * ew_k, 0.0), minlength=n_k)
        s_net_k = np.bincount(inv, weights=np.where(king_dmask, gex_unit * ew_k, 0.0), minlength=n_k)
    else:
        s_flow_k = s_flow
        s_net_k = np.bincount(inv, weights=np.where(king_dmask, gex_unit * ew, 0.0), minlength=n_k)

    if king_mode == "abs_flow":
        king = float(uniq_k[km][np.argmax(np.abs(s_flow_k[km]))])
    elif king_mode == "pos_flow":
        king = float(uniq_k[km][np.argmax(s_flow_k[km])])
    elif king_mode == "pos_net":
        king = float(uniq_k[km][np.argmax(s_net_k[km])])
    elif king_mode == "abs_net":
        king = float(uniq_k[km][np.argmax(np.abs(s_net_k[km]))])
    elif king_mode == "gross_gex":
        s_gross_k = np.bincount(inv, weights=np.where(king_dmask, np.abs(gex_unit * ew), 0.0), minlength=n_k)
        king = float(uniq_k[km][np.argmax(s_gross_k[km])])
    else:
        king = float(uniq_k[km][np.argmax(np.abs(s_flow_k[km]))])

    # 4. Charm & VEX levels
    ew_chm = _dte_weights(D, cfg["charm_dte_weight"]) if "charm_dte_weight" in cfg else ew
    ew_vex = _dte_weights(D, cfg["vex_dte_weight"]) if "vex_dte_weight" in cfg else ew
    vex_lvl_logvol = cfg.get("vex_lvl_logvol", False)
    vex_lvl_use_eff = cfg.get("vex_lvl_use_eff", False)
    vex_for_lvl = (vex_raw_unit * (IV / 0.20)) if vex_lvl_logvol else (vex_unit if vex_lvl_use_eff else vex_raw_unit)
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
        king = _snap_cent(king, king_dmask, np.abs(flow_core_c), hw_aux)
        charm_lvl = _snap_cent(charm_lvl, D <= charm_max_dte, np.abs(chm_unit * ew_chm), hw_aux)
        vex_lvl = _snap_cent(vex_lvl, D <= vex_max_dte, np.abs(vex_for_lvl * ew_vex), hw_aux)

    return {
        "cw1": cw[0], "cw2": cw[1],
        "pw1": pw[0], "pw2": pw[1],
        "king": king,
        "charm": charm_lvl,
        "vex": vex_lvl,
        "flip": flip_mnq,
        "em": float(em_mnq),
    }


def compute_levels_series(df_split, by_date, cfg):
    n = len(df_split)
    spots = df_split["close_mnq"].to_numpy(dtype=np.float64)
    qqqs = df_split["close_qqq"].to_numpy(dtype=np.float64)
    ratios = df_split["ratio"].to_numpy(dtype=np.float64)
    ratios_5d = df_split["ratio_5d"].to_numpy(dtype=np.float64)
    dates = df_split["date"].to_list()

    out = {k: np.full(n, np.nan) for k in ("cw1", "pw1", "king", "charm", "vex", "flip", "em")}
    for i in range(n):
        ch = by_date.get(dates[i])
        if ch is None:
            continue
        res = compute_day_mnq_levels_v4(qqqs[i], spots[i], ratios[i], ratios_5d[i], ch, cfg)
        if res is None:
            continue
        for k in out:
            out[k][i] = res[k]
    return out


def fast_metrics(df_split, lvls, touch_pts=25.0):
    """Fast permutation-free metrics for screening & year-by-year stability."""
    spots = df_split["close_mnq"].to_numpy(dtype=np.float64)
    nh = df_split["next_high_mnq"].to_numpy(dtype=np.float64)
    nl = df_split["next_low_mnq"].to_numpy(dtype=np.float64)
    nc = df_split["next_close_mnq"].to_numpy(dtype=np.float64)

    cw1, pw1 = lvls["cw1"], lvls["pw1"]
    king, charm, vex, flip, em = lvls["king"], lvls["charm"], lvls["vex"], lvls["flip"], lvls["em"]

    vc = ~np.isnan(cw1)
    tc = vc & (nh >= cw1 - touch_pts)
    hc = tc & (nc <= cw1)
    n_cw, h_cw = int(np.sum(tc)), int(np.sum(hc))
    b_cw = float(np.mean(cw1[tc] - nc[tc])) if n_cw > 0 else np.nan

    vp = ~np.isnan(pw1)
    tp = vp & (nl <= pw1 + touch_pts)
    hp = tp & (nc >= pw1)
    n_pw, h_pw = int(np.sum(tp)), int(np.sum(hp))
    b_pw = float(np.mean(nc[tp] - pw1[tp])) if n_pw > 0 else np.nan

    n_w = n_cw + n_pw
    h_w = h_cw + h_pw
    r_w = h_w / n_w if n_w > 0 else np.nan
    b_w = float(np.mean(np.concatenate([cw1[tc] - nc[tc], nc[tp] - pw1[tp]]))) if n_w > 0 else np.nan

    # King pin within +/-0.5%
    vk = ~np.isnan(king)
    k_rate = float(np.mean(np.abs(nc[vk] - king[vk]) / spots[vk] <= 0.005)) if np.any(vk) else np.nan
    k_em25 = float(np.mean(np.abs(nc[vk] - king[vk]) <= 0.25 * em[vk])) if np.any(vk) else np.nan

    # Charm & VEX directional holds
    def _dir(lvl):
        v = ~np.isnan(lvl)
        above = v & (lvl >= spots)
        below = v & (lvl < spots)
        ta = above & (nh >= lvl - touch_pts)
        ha = ta & (nc <= lvl)
        tb = below & (nl <= lvl + touch_pts)
        hb = tb & (nc >= lvl)
        nt = int(np.sum(ta) + np.sum(tb))
        ht = int(np.sum(ha) + np.sum(hb))
        if nt == 0:
            return 0, np.nan, np.nan
        bnc = np.concatenate([lvl[ta] - nc[ta], nc[tb] - lvl[tb]])
        return nt, ht / nt, float(np.mean(bnc))

    n_ch, r_ch, b_ch = _dir(charm)
    n_vx, r_vx, b_vx = _dir(vex)

    # Flip
    vf = ~np.isnan(flip)
    rng_pct = (nh - nl) / spots * 100.0
    rng_pts = nh - nl
    pg = vf & (spots >= flip)
    ng = vf & (spots < flip)
    n_pos, n_neg = int(np.sum(pg)), int(np.sum(ng))
    if n_pos >= 5 and n_neg >= 5:
        ratio_pct = float(np.mean(rng_pct[ng]) / np.mean(rng_pct[pg]))
        spread_pts = float(np.mean(rng_pts[ng]) - np.mean(rng_pts[pg]))
        t_stat, p_val = stats.ttest_ind(rng_pct[ng], rng_pct[pg], equal_var=False)
    else:
        ratio_pct, spread_pts, t_stat, p_val = np.nan, np.nan, np.nan, np.nan

    # EM
    ve = ~np.isnan(em)
    em_in = float(np.mean(np.abs(nc[ve] - spots[ve]) <= em[ve])) if np.any(ve) else np.nan
    em_hl = float(np.mean((nh[ve] <= spots[ve] + em[ve]) & (nl[ve] >= spots[ve] - em[ve]))) if np.any(ve) else np.nan

    return {
        "n_days": len(df_split),
        "walls_n": n_w, "walls_held": h_w, "walls_rate": r_w, "walls_bnc": b_w,
        "cw1_n": n_cw, "cw1_rate": (h_cw / n_cw if n_cw else np.nan), "cw1_bnc": b_cw,
        "pw1_n": n_pw, "pw1_rate": (h_pw / n_pw if n_pw else np.nan), "pw1_bnc": b_pw,
        "king_rate": k_rate, "king_em25": k_em25,
        "charm_n": n_ch, "charm_rate": r_ch, "charm_bnc": b_ch,
        "vex_n": n_vx, "vex_rate": r_vx, "vex_bnc": b_vx,
        "flip_npos": n_pos, "flip_nneg": n_neg, "flip_ratio": ratio_pct, "flip_spread_pts": spread_pts,
        "flip_t": float(t_stat) if not np.isnan(t_stat) else np.nan,
        "flip_p": float(p_val) if not np.isnan(p_val) else np.nan,
        "em_close_in": em_in, "em_hl_in": em_hl,
    }


def full_eval_v4(df_split, by_date, cfg, touch_pts=25.0, seed=42, include_trader_stats=False, lvls=None):
    if lvls is None:
        lvls = compute_levels_series(df_split, by_date, cfg)
    n = len(df_split)
    spots = df_split["close_mnq"].to_numpy(dtype=np.float64)
    nh = df_split["next_high_mnq"].to_numpy(dtype=np.float64)
    nl = df_split["next_low_mnq"].to_numpy(dtype=np.float64)
    nc = df_split["next_close_mnq"].to_numpy(dtype=np.float64)

    cw1, pw1 = lvls["cw1"], lvls["pw1"]
    king, charm, vex, flip, em = lvls["king"], lvls["charm"], lvls["vex"], lvls["flip"], lvls["em"]

    rng = np.random.default_rng(seed)
    res_cw = perm_hold_test(cw1, spots, nh, nl, nc, "res", touch_pts, rng)
    res_pw = perm_hold_test(pw1, spots, nh, nl, nc, "sup", touch_pts, rng)
    res_walls = perm_combined_walls(cw1, pw1, spots, nh, nl, nc, touch_pts, rng)
    res_king = perm_hold_test(king, spots, nh, nl, nc, "king_pin", touch_pts, rng)
    vk = ~np.isnan(king)
    res_king["close_50pt_rate"] = float(np.mean(np.abs(nc[vk] - king[vk]) <= 50.0)) if np.any(vk) else np.nan
    res_king["close_025em_rate"] = float(np.mean(np.abs(nc[vk] - king[vk]) <= 0.25 * em[vk])) if np.any(vk) else np.nan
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
        u_stat, mw_p = stats.mannwhitneyu(rng_pct[neg_g], rng_pct[pos_g], alternative="greater")
        flip_res = {
            "n_pos": n_pos, "n_neg": n_neg,
            "pos_pct_mean": float(np.mean(rng_pct[pos_g])), "neg_pct_mean": float(np.mean(rng_pct[neg_g])),
            "pos_pct_med": float(np.median(rng_pct[pos_g])), "neg_pct_med": float(np.median(rng_pct[neg_g])),
            "pos_pts_mean": float(np.mean(rng_pts[pos_g])), "neg_pts_mean": float(np.mean(rng_pts[neg_g])),
            "pos_pts_med": float(np.median(rng_pts[pos_g])), "neg_pts_med": float(np.median(rng_pts[neg_g])),
            "ratio_pct": float(np.mean(rng_pct[neg_g]) / np.mean(rng_pct[pos_g])),
            "ratio_pts": float(np.mean(rng_pts[neg_g]) / np.mean(rng_pts[pos_g])),
            "spread_pts": float(np.mean(rng_pts[neg_g]) - np.mean(rng_pts[pos_g])),
            "t_stat": float(t_stat), "p": float(p_val), "mw_p": float(mw_p),
        }
    else:
        flip_res = {"n_pos": n_pos, "n_neg": n_neg, "ratio_pct": np.nan, "p": np.nan, "mw_p": np.nan}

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
