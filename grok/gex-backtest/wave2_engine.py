import math
import json
import numpy as np
import pandas as pd
from scipy import stats
from scipy.special import ndtr

RATE = 0.04
CONTRACT = 100.0
MIN_GAP_MNQ = 125.0
N_WALLS = 2
N_PERM = 500

FORMULA_A1_CFG = dict(
    min_dte=1, max_dte=14, dte_weight="equal", oi_mode="oi",
    wall_mode="net_gex", wall_cap_pct=0.05, king_cap_pct=0.05,
    mnq_bin=50.0, flip_mode="spot_sweep",
    charm_cap_pct="1em", vex_cap_pct="1em", charm_t_floor_days=2.0,
    em_mode="atm_iv_sqrt252", conv_mode="close_ratio",
)

REPO_BASELINE_CFG = dict(
    min_dte=0, max_dte=45, dte_weight="equal", oi_mode="oi",
    wall_mode="call_put_only", wall_cap_pct=None, king_cap_pct=None,
    mnq_bin=0.0, flip_mode="spot_sweep",
    charm_cap_pct=0.10, vex_cap_pct=0.10, charm_t_floor_days=None,
    em_mode="atm_iv_sqrt252", conv_mode="close_ratio",
)


def load_yf_json(path):
    with open(path) as f:
        j = json.load(f)
    r = j["chart"]["result"][0]
    ts = r["timestamp"]
    q = r["indicators"]["quote"][0]
    rows = []
    for i, t in enumerate(ts):
        dt = pd.Timestamp(t, unit="s", tz="UTC").tz_convert("America/New_York").normalize().tz_localize(None)
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        if o is not None and h is not None and l is not None and c is not None:
            rows.append({"date": dt, "open": float(o), "high": float(h), "low": float(l), "close": float(c)})
    return pd.DataFrame(rows).drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)


def is_third_friday_opex(exp_series):
    # Standard 3rd Friday: weekday==4 and 15<=day<=21
    # Also handle Good Friday holiday shift to 3rd Thursday in April (month==4, weekday==3, 14<=day<=20)
    wd = exp_series.dt.weekday
    day = exp_series.dt.day
    mon = exp_series.dt.month
    std = (wd == 4) & (day >= 15) & (day <= 21)
    gf = (mon == 4) & (wd == 3) & (day >= 14) & (day <= 20)
    return (std | gf).astype(np.int8)


def load_3yr_mnq_data_wave2(data_dir=None):
    import os
    from multiyear_engine import resolve_data_dir
    dd = resolve_data_dir(data_dir)
    mnq = load_yf_json(os.path.join(dd, "mnq_f_2023_2025.json"))
    nq = load_yf_json(os.path.join(dd, "nq_f_2023_2025.json"))
    fut = mnq.set_index("date").combine_first(nq.set_index("date")).reset_index().sort_values("date")

    und = pd.read_parquet(os.path.join(dd, "qqq_underlying.parquet"))
    und["date"] = pd.to_datetime(und["date"]).dt.normalize()
    und = und[(und["date"] >= "2023-01-01") & (und["date"] <= "2025-12-31")].sort_values("date").reset_index(drop=True)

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

    # Load all 3 years of QQQ options and compute exact day-over-day delta_oi per (expiration, strike, type)
    dfs = []
    for yr in [2023, 2024, 2025]:
        opt = pd.read_parquet(
            os.path.join(dd, f"qqq_options_{yr}.parquet"),
            columns=["date", "expiration", "strike", "type", "implied_volatility", "open_interest", "volume", "mark"],
        )
        dfs.append(opt)
    all_opt = pd.concat(dfs, ignore_index=True)
    total_rows = len(all_opt)

    all_opt["date"] = pd.to_datetime(all_opt["date"]).dt.normalize()
    all_opt["expiration"] = pd.to_datetime(all_opt["expiration"]).dt.normalize()
    all_opt["dte"] = (all_opt["expiration"] - all_opt["date"]).dt.days
    all_opt["is_call"] = (all_opt["type"] == "call").astype(np.int8)
    all_opt["is_monthly"] = is_third_friday_opex(all_opt["expiration"])

    # Compute exact day-over-day delta_oi = OI_t - OI_{t-1} using previous trading day's snapshot
    all_opt = all_opt.sort_values(["date"]).reset_index(drop=True)
    by_date = {}
    prev_oi_map = None
    for dt, g in all_opt.groupby("date", sort=True):
        exp_ns = g["expiration"].to_numpy(dtype="datetime64[D]").astype(np.int64)
        strikes = g["strike"].to_numpy(dtype=np.float64)
        is_call = g["is_call"].to_numpy(dtype=np.int8)
        oi = g["open_interest"].to_numpy(dtype=np.float64)

        # Build fast integer/tuple keys: (exp_day_int, strike_cents, is_call)
        strike_c = np.round(strikes * 100.0).astype(np.int64)
        keys = (exp_ns << 32) | (strike_c << 1) | is_call.astype(np.int64)

        if prev_oi_map is None:
            doi = np.zeros_like(oi)
        else:
            prev_vals = np.fromiter((prev_oi_map.get(int(k), 0.0) for k in keys), dtype=np.float64, count=len(keys))
            doi = oi - prev_vals

        prev_oi_map = dict(zip(keys.tolist(), oi.tolist()))

        by_date[dt] = {
            "strike": strikes,
            "dte": g["dte"].to_numpy(dtype=np.int32),
            "is_call": is_call,
            "is_monthly": g["is_monthly"].to_numpy(dtype=np.int8),
            "iv": g["implied_volatility"].to_numpy(dtype=np.float64),
            "oi": oi,
            "doi": doi,
            "vol": g["volume"].to_numpy(dtype=np.float64),
            "mark": g["mark"].to_numpy(dtype=np.float64),
        }

    return df, by_date, total_rows


def bs_greeks_vec(S, K, T, iv, is_call=None):
    sq = np.sqrt(T)
    denom = iv * sq
    d1 = (np.log(S / K) + (RATE + 0.5 * iv * iv) * T) / denom
    d2 = d1 - denom
    phi = np.exp(-0.5 * d1 * d1) / math.sqrt(2.0 * math.pi)
    gamma = phi / (S * denom)
    vanna = -phi * d2 / iv
    charm = -phi * (2.0 * RATE * T - d2 * denom) / (2.0 * T * denom) / 365.0
    if is_call is not None:
        nd1 = ndtr(d1)
        abs_delta = np.where(is_call == 1, nd1, 1.0 - nd1)
        return gamma, vanna, charm, abs_delta
    return gamma, vanna, charm


def pick_walls_arr(strikes, scores, biggest_first=True, min_gap=MIN_GAP_MNQ, n=N_WALLS):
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


def map_qqq_to_mnq(k_qqq, spot_qqq, spot_mnq, ratio, ratio_5d, conv_mode):
    if conv_mode == "close_ratio":
        return k_qqq * ratio
    elif conv_mode == "ratio_5d":
        return k_qqq * ratio_5d
    elif conv_mode == "additive_5d":
        return spot_mnq + (k_qqq - spot_qqq) * ratio_5d
    elif conv_mode == "additive_40x":
        return spot_mnq + (k_qqq - spot_qqq) * 40.0
    return k_qqq * ratio


def smooth_profile(uniq_k, arr, mode, bin_size=50.0):
    if mode is None or len(uniq_k) == 0:
        return arr
    if mode == "tri3":
        # Exact spatial triangular [0.25, 0.5, 0.25] on bin_size grid
        step = bin_size if bin_size and bin_size > 0 else 50.0
        lookup = dict(zip(np.round(uniq_k, 4).tolist(), arr.tolist()))
        out = np.empty_like(arr)
        for i, k in enumerate(uniq_k):
            kr = round(float(k), 4)
            km = round(float(k - step), 4)
            kp = round(float(k + step), 4)
            out[i] = 0.25 * lookup.get(km, 0.0) + 0.50 * lookup.get(kr, 0.0) + 0.25 * lookup.get(kp, 0.0)
        return out
    elif mode in ("gauss50", "gauss75", "gauss100"):
        sigma = 50.0 if mode == "gauss50" else (75.0 if mode == "gauss75" else 100.0)
        diff = uniq_k[:, None] - uniq_k[None, :]
        W = np.exp(-0.5 * (diff / sigma) ** 2)
        # Do NOT row-normalize over sparse strikes or isolated spikes get inflated; normalize by constant kernel mass
        # Using unnormalized sum (matched filter / KDE) preserves true cluster magnitude!
        return W @ arr
    return arr


def _resolve_dist(spec, spot_mnq, em_mnq):
    if spec is None:
        return None
    if isinstance(spec, str):
        if spec.endswith("em"):
            mult = float(spec[:-2])
            return mult * em_mnq
        elif spec.endswith("pts"):
            return float(spec[:-3])
        return float(spec) * spot_mnq
    return float(spec) * spot_mnq


def _resolve_min_dist(spec, em_mnq):
    if spec is None:
        return 0.0
    if isinstance(spec, str):
        if spec.endswith("em"):
            return float(spec[:-2]) * em_mnq
        elif spec.endswith("pts"):
            return float(spec[:-3])
    return float(spec)


def compute_day_mnq_levels(spot_qqq, spot_mnq, ratio, ratio_5d, ch, cfg):
    min_dte = cfg.get("min_dte", 1)
    max_dte = cfg.get("max_dte", 14)
    # Support asymmetric max_dte for Put Wall / Call Wall
    pw_max_dte = cfg.get("pw_max_dte", max_dte)
    cw_max_dte = cfg.get("cw_max_dte", max_dte)
    load_max_dte = max(max_dte, pw_max_dte, cw_max_dte)

    dte = ch["dte"]
    iv = ch["iv"]
    oi = ch["oi"]
    doi = ch["doi"]
    vol = ch["vol"]
    is_monthly = ch["is_monthly"]

    oi_mode = cfg.get("oi_mode", "oi")
    if oi_mode == "oi":
        eff_oi = oi
    elif oi_mode == "oi_plus_0.5pos_doi":
        eff_oi = oi + 0.5 * np.maximum(doi, 0.0)
    elif oi_mode == "oi_plus_1.0pos_doi":
        eff_oi = oi + 1.0 * np.maximum(doi, 0.0)
    elif oi_mode == "oi_plus_2.0pos_doi":
        eff_oi = oi + 2.0 * np.maximum(doi, 0.0)
    elif oi_mode == "pos_doi_only":
        eff_oi = np.maximum(doi, 0.0)
    elif oi_mode == "abs_doi_only":
        eff_oi = np.abs(doi)
    elif oi_mode == "oi_plus_0.5vol":
        eff_oi = oi + 0.5 * vol
    elif oi_mode == "oi_plus_1.0vol":
        eff_oi = oi + vol
    else:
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

    dte_weight = cfg.get("dte_weight", "equal")
    if dte_weight == "front2":
        uniq_d = np.sort(np.unique(D[D <= max_dte]))[:2]
        fmask = np.isin(D, uniq_d)
        K, D, is_call, is_mon, IV, W_oi, mark = K[fmask], D[fmask], is_call[fmask], is_mon[fmask], IV[fmask], W_oi[fmask], mark[fmask]

    T = np.maximum(D.astype(np.float64), 0.5) / 365.0

    if dte_weight in ("equal", "front2"):
        ew = np.ones_like(T)
    elif dte_weight == "inv_sqrt":
        ew = 1.0 / np.sqrt(np.maximum(D.astype(np.float64), 1.0))
    elif dte_weight == "exp_decay_7":
        ew = np.exp(-D.astype(np.float64) / 7.0)
    elif dte_weight == "exp_decay_14":
        ew = np.exp(-D.astype(np.float64) / 14.0)
    elif dte_weight == "exp_decay_21":
        ew = np.exp(-D.astype(np.float64) / 21.0)
    else:
        ew = np.ones_like(T)

    # Monthly OpEx boost
    opex_mult = cfg.get("monthly_opex_mult", 1.0)
    if opex_mult != 1.0:
        ew = ew * np.where(is_mon == 1, opex_mult, 1.0)

    # Expected Move in QQQ, then converted to MNQ points (always from core D <= max_dte)
    core_d = D <= max_dte
    if not np.any(core_d):
        core_d = np.ones_like(D, dtype=bool)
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
    em_qqq = spot_qqq * atm_iv * math.sqrt(1.0 / 252.0)

    conv_mode = cfg.get("conv_mode", "close_ratio")
    em_mult = ratio_5d if conv_mode in ("ratio_5d", "additive_5d") else (40.0 if conv_mode == "additive_40x" else ratio)
    em_mnq = em_qqq * em_mult

    # Greeks + abs_delta
    gam, van, chm, abs_delta = bs_greeks_vec(spot_qqq, K, T, IV, is_call=is_call)
    if cfg.get("charm_t_floor_days") is not None:
        T_ch = np.maximum(D.astype(np.float64), cfg["charm_t_floor_days"]) / 365.0
        _, _, chm = bs_greeks_vec(spot_qqq, K, T_ch, IV)

    # Optional OTM-only & Delta-band filters
    otm_only = cfg.get("otm_only", False)
    delta_band = cfg.get("delta_band", None)  # tuple (lo, hi)
    filter_scope = cfg.get("filter_scope", "all")  # "all" or "walls_king"

    pos_mask = np.ones_like(K, dtype=bool)
    if otm_only is True or otm_only == "walls_only":
        pos_mask = pos_mask & (((is_call == 1) & (K >= spot_qqq)) | ((is_call == 0) & (K <= spot_qqq)))
    if delta_band is not None:
        d_lo, d_hi = delta_band
        pos_mask = pos_mask & (abs_delta >= d_lo) & (abs_delta <= d_hi)

    sign = np.where(is_call == 1, 1.0, -1.0)
    gex_raw = sign * gam * W_oi * ew * CONTRACT * spot_qqq * spot_qqq * 0.01
    charm_raw = sign * chm * W_oi * ew * CONTRACT * spot_qqq
    vex_raw = sign * van * W_oi * ew * CONTRACT * spot_qqq * 0.01

    # Mask for core (walls/king/charm/vex)
    if filter_scope == "all" and otm_only != "walls_only":
        wk_mask = pos_mask & core_d
        cv_mask = pos_mask & core_d
        flip_pos_mask = pos_mask & core_d
    else:
        wk_mask = pos_mask & core_d
        cv_mask = core_d
        flip_pos_mask = core_d

    # Project strikes to MNQ space
    K_mnq = map_qqq_to_mnq(K, spot_qqq, spot_mnq, ratio, ratio_5d, conv_mode)
    mnq_bin = cfg.get("mnq_bin", 50.0)
    if mnq_bin and mnq_bin > 0:
        K_agg = np.round(K_mnq / mnq_bin) * mnq_bin
    else:
        K_agg = K_mnq

    uniq_k, inv = np.unique(K_agg, return_inverse=True)
    n_k = len(uniq_k)

    # Core GEX / VEX / Charm profiles
    gex_wk = np.where(wk_mask, gex_raw, 0.0)
    vex_wk = np.where(wk_mask, vex_raw, 0.0)
    call_gex = np.where(wk_mask & (is_call == 1), gex_raw, 0.0)
    put_gex = np.where(wk_mask & (is_call == 0), gex_raw, 0.0)

    s_call = np.bincount(inv, weights=call_gex, minlength=n_k)
    s_put = np.bincount(inv, weights=put_gex, minlength=n_k)
    s_net = s_call + s_put
    s_vex_wk = np.bincount(inv, weights=vex_wk, minlength=n_k)

    # Optional Vanna-GEX composite flow for walls/king
    vanna_beta = cfg.get("vanna_beta", 0.0)
    s_flow = s_net + vanna_beta * s_vex_wk

    # Optional asymmetric DTE profiles for CW and PW
    if cw_max_dte != max_dte:
        cw_dmask = pos_mask & (D <= cw_max_dte)
        s_flow_cw = np.bincount(inv, weights=np.where(cw_dmask, gex_raw + vanna_beta * vex_raw, 0.0), minlength=n_k)
    else:
        s_flow_cw = s_flow

    if pw_max_dte != max_dte:
        pw_dmask = pos_mask & (D <= pw_max_dte)
        s_flow_pw = np.bincount(inv, weights=np.where(pw_dmask, gex_raw + vanna_beta * vex_raw, 0.0), minlength=n_k)
    else:
        s_flow_pw = s_flow

    # Optional kernel smoothing
    ksmooth = cfg.get("kernel_smooth", None)
    if ksmooth is not None:
        s_flow_cw = smooth_profile(uniq_k, s_flow_cw, ksmooth, mnq_bin)
        s_flow_pw = smooth_profile(uniq_k, s_flow_pw, ksmooth, mnq_bin)
        s_flow = smooth_profile(uniq_k, s_flow, ksmooth, mnq_bin)

    # Charm & VEX profiles
    s_charm = np.bincount(inv, weights=np.where(cv_mask, charm_raw, 0.0), minlength=n_k)
    s_vex = np.bincount(inv, weights=np.where(cv_mask, vex_raw, 0.0), minlength=n_k)
    if ksmooth is not None and cfg.get("smooth_cv", False):
        s_charm = smooth_profile(uniq_k, s_charm, ksmooth, mnq_bin)
        s_vex = smooth_profile(uniq_k, s_vex, ksmooth, mnq_bin)

    # Walls in MNQ space
    wall_mode = cfg.get("wall_mode", "net_gex")
    wall_cap_spec = cfg.get("wall_cap_spec", cfg.get("wall_cap_pct", 0.05))
    cw_cap_spec = cfg.get("cw_cap_spec", wall_cap_spec)
    pw_cap_spec = cfg.get("pw_cap_spec", wall_cap_spec)

    cw_cap_pts = _resolve_dist(cw_cap_spec, spot_mnq, em_mnq)
    pw_cap_pts = _resolve_dist(pw_cap_spec, spot_mnq, em_mnq)
    min_dist_pts = _resolve_min_dist(cfg.get("wall_min_dist", None), em_mnq)
    cw_min_dist = _resolve_min_dist(cfg.get("cw_min_dist", cfg.get("wall_min_dist", None)), em_mnq)
    pw_min_dist = _resolve_min_dist(cfg.get("pw_min_dist", cfg.get("wall_min_dist", None)), em_mnq)

    above_mask = uniq_k >= (spot_mnq + cw_min_dist)
    below_mask = uniq_k <= (spot_mnq - pw_min_dist)
    if cw_cap_pts is not None:
        above_mask = above_mask & (uniq_k <= spot_mnq + cw_cap_pts)
    if pw_cap_pts is not None:
        below_mask = below_mask & (uniq_k >= spot_mnq - pw_cap_pts)

    # Fallbacks if empty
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
    king_arr = s_flow if cfg.get("king_use_flow", True) else s_net
    king = float(uniq_k[km][np.argmax(np.abs(king_arr[km]))])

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

    # Gamma Flip (spot sweep, with optional spot-vol leverage effect k)
    flip_mode = cfg.get("flip_mode", "spot_sweep")
    flip_spot_vol_k = cfg.get("flip_spot_vol_k", 0.0)
    flip_mnq = np.nan
    if flip_mode == "spot_sweep":
        wide = cfg.get("flip_wide_grid", False)
        k_lo, k_hi = (0.70, 1.30) if wide else (0.75, 1.25)
        fmask = flip_pos_mask & (K >= spot_qqq * k_lo) & (K <= spot_qqq * k_hi)
        if not np.any(fmask):
            fmask = flip_pos_mask
        Kf = K[fmask]
        IVf = IV[fmask]
        Tf = T[fmask]
        Wf = (np.where(is_call[fmask] == 1, 1.0, -1.0) * W_oi[fmask] * ew[fmask] * CONTRACT * 0.01)
        grid = spot_qqq * (np.linspace(0.85, 1.15, 151) if wide else np.linspace(0.92, 1.08, 81))
        S_col = grid[:, None]
        sqT = np.sqrt(Tf)[None, :]
        if flip_spot_vol_k and flip_spot_vol_k != 0.0:
            alpha = S_col / spot_qqq
            IV_grid = np.maximum(0.05, IVf[None, :] * (1.0 - flip_spot_vol_k * (alpha - 1.0)))
        else:
            IV_grid = IVf[None, :]
        den_f = IV_grid * sqT
        d1_f = (np.log(S_col / Kf[None, :]) + (RATE + 0.5 * IV_grid ** 2) * Tf[None, :]) / den_f
        phi_f = np.exp(-0.5 * d1_f * d1_f) / math.sqrt(2.0 * math.pi)
        tot_g = np.sum((phi_f * S_col / den_f) * Wf[None, :], axis=1)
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


def perm_hold_test(levels, spots, nh, nl, nc, mode, touch_pts=10.0, rng=None):
    valid = ~np.isnan(levels)
    L = levels[valid]
    S = spots[valid]
    H = nh[valid]
    Lo = nl[valid]
    C = nc[valid]
    n = len(L)
    if n == 0:
        return {"n": 0, "held": 0, "broke": 0, "rate": np.nan, "rand": np.nan, "edge_pp": np.nan, "p": np.nan, "bounce_pts": np.nan}

    d = (L - S) / S

    def eval_levels(lv):
        if mode == "res":
            touched = H >= (lv - touch_pts)
            nt = int(np.sum(touched))
            if nt == 0:
                return 0, 0, np.nan, np.nan
            held_arr = C[touched] <= lv[touched]
            nh_cnt = int(np.sum(held_arr))
            bounce = float(np.mean(lv[touched] - C[touched]))
            return nt, nh_cnt, nh_cnt / nt, bounce
        elif mode == "sup":
            touched = Lo <= (lv + touch_pts)
            nt = int(np.sum(touched))
            if nt == 0:
                return 0, 0, np.nan, np.nan
            held_arr = C[touched] >= lv[touched]
            nh_cnt = int(np.sum(held_arr))
            bounce = float(np.mean(C[touched] - lv[touched]))
            return nt, nh_cnt, nh_cnt / nt, bounce
        elif mode == "dir":
            is_res = lv >= S
            touched = np.where(is_res, H >= (lv - touch_pts), Lo <= (lv + touch_pts))
            nt = int(np.sum(touched))
            if nt == 0:
                return 0, 0, np.nan, np.nan
            held_arr = np.where(is_res[touched], C[touched] <= lv[touched], C[touched] >= lv[touched])
            nh_cnt = int(np.sum(held_arr))
            bounce = float(np.mean(np.where(is_res[touched], lv[touched] - C[touched], C[touched] - lv[touched])))
            return nt, nh_cnt, nh_cnt / nt, bounce
        elif mode == "king_pin":
            pinned = np.abs(C - lv) / S <= 0.005
            touched = (Lo - touch_pts <= lv) & (lv <= H + touch_pts)
            np_cnt = int(np.sum(pinned))
            return int(n), np_cnt, np_cnt / n, float(np.mean(touched))

    nt, nh_cnt, rate, extra = eval_levels(L)
    if nt == 0 or np.isnan(rate):
        return {"n": nt, "held": 0, "broke": 0, "rate": np.nan, "rand": np.nan, "edge_pp": np.nan, "p": np.nan, "bounce_pts": np.nan}

    if rng is None:
        rng = np.random.default_rng(42)

    rand_rates = np.empty(N_PERM, dtype=np.float64)
    for p in range(N_PERM):
        perm_d = rng.permutation(d)
        R = S * (1.0 + perm_d)
        _, _, rr, _ = eval_levels(R)
        rand_rates[p] = rr

    valid_r = rand_rates[~np.isnan(rand_rates)]
    rand_mean = float(np.mean(valid_r)) if len(valid_r) else np.nan
    edge_pp = (rate - rand_mean) * 100.0 if not np.isnan(rand_mean) else np.nan
    p_val = float((np.sum(valid_r >= rate) + 1) / (len(valid_r) + 1)) if len(valid_r) else np.nan
    return {
        "n": nt, "held": nh_cnt, "broke": nt - nh_cnt,
        "rate": rate, "rand": rand_mean, "edge_pp": edge_pp, "p": p_val, "bounce_pts": extra
    }


def perm_combined_walls(cw1, pw1, spots, nh, nl, nc, touch_pts=10.0, rng=None):
    if rng is None:
        rng = np.random.default_rng(42)
    vc = ~np.isnan(cw1)
    vp = ~np.isnan(pw1)
    dc = (cw1[vc] - spots[vc]) / spots[vc]
    dp = (pw1[vp] - spots[vp]) / spots[vp]

    def eval_pair(lc, lp):
        tc = nh[vc] >= (lc - touch_pts)
        tp = nl[vp] <= (lp + touch_pts)
        nt = int(np.sum(tc) + np.sum(tp))
        if nt == 0:
            return 0, 0, np.nan, np.nan
        hc = int(np.sum(nc[vc][tc] <= lc[tc]))
        hp = int(np.sum(nc[vp][tp] >= lp[tp]))
        b_all = np.concatenate([lc[tc] - nc[vc][tc], nc[vp][tp] - lp[tp]])
        return nt, hc + hp, (hc + hp) / nt, float(np.mean(b_all))

    nt, nh_cnt, rate, bounce = eval_pair(cw1[vc], pw1[vp])
    if nt == 0:
        return {"n": 0, "held": 0, "broke": 0, "rate": np.nan, "rand": np.nan, "edge_pp": np.nan, "p": np.nan, "bounce_pts": np.nan}

    rand_rates = np.empty(N_PERM, dtype=np.float64)
    for p in range(N_PERM):
        rc = spots[vc] * (1.0 + rng.permutation(dc))
        rp = spots[vp] * (1.0 + rng.permutation(dp))
        _, _, rr, _ = eval_pair(rc, rp)
        rand_rates[p] = rr
    valid_r = rand_rates[~np.isnan(rand_rates)]
    rand_mean = float(np.mean(valid_r))
    edge_pp = (rate - rand_mean) * 100.0
    p_val = float((np.sum(valid_r >= rate) + 1) / (len(valid_r) + 1))
    return {
        "n": nt, "held": nh_cnt, "broke": nt - nh_cnt,
        "rate": rate, "rand": rand_mean, "edge_pp": edge_pp, "p": p_val, "bounce_pts": bounce
    }


def evaluate_config_mnq(df_split, by_date, cfg, touch_pts=10.0, seed=42):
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
        res = compute_day_mnq_levels(qqqs[i], spots[i], ratios[i], ratios_5d[i], ch, cfg)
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

    return {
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
