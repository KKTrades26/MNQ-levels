"""
Daily job: pulls QQQ options (free, delayed), works out the gamma levels,
converts them to MNQ, and writes docs/data/levels.json for the website.
Run by GitHub Actions on a schedule. Also runnable by hand:  python engine/update_levels.py
Optional:  --mnq 28126   (use this MNQ price instead of fetching it)
Optional:  --chain-only  (refresh levels + compact chain only; skip history, bias, live, shadow)
"""
import json, math, os, sys
from datetime import datetime, timedelta
sys.path.insert(0, os.path.dirname(__file__))
import gex

OUT = os.path.join(os.path.dirname(__file__), "..", "docs", "data", "levels.json")
COMPACT_OUT = os.path.join(os.path.dirname(__file__), "..", "docs", "data", "chain_compact.json")
LAST_MNQ_BARS = None


def et_now():
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("America/New_York"))


def get_mnq():
    """MNQ price that matches the moment of the QQQ price: the 3:59 PM ET candle close if the
    stock market is closed, the latest price if it is open. Returns (price, source) or (None, why)."""
    global LAST_MNQ_BARS
    LAST_MNQ_BARS = None
    try:
        import mnq_feed
        df, bar_src = mnq_feed.load_bars()
        df = gex.clean_close_series(df)
        if df is None or len(df) == 0:
            return None, "no MNQ data"
        idx = df.index.tz_convert("America/New_York") if df.index.tz is not None else df.index
        df = df.copy(); df.index = idx
        LAST_MNQ_BARS = df
        is_open, day = gex.market_state()
        if is_open:
            px = gex.finite_price(df["Close"].iloc[-1])
            if px is None:
                return None, "MNQ live price is NaN"
            return px, "MNQ live price"
        want = df[(df.index.date == day) & (df.index.hour == 15) & (df.index.minute == 59)]
        if len(want):
            px = gex.finite_price(want["Close"].iloc[-1])
            if px is not None:
                return px, f"MNQ 3:59 PM ET close on {day}"
        now_et = et_now()
        if now_et.date() == day and now_et.hour < 17:
            return None, "WAIT: the 3:59 PM candle is not available yet (Yahoo is delayed)"
        before = df[(df.index.date == day) & ((df.index.hour < 16))]
        if len(before):
            px = gex.finite_price(before["Close"].iloc[-1])
            if px is not None:
                return px, f"MNQ last candle before 4 PM on {day}"
        return None, "no 3:59 candle found"
    except Exception as e:
        return None, f"MNQ fetch failed: {e}"


def build(spot, opts, mnq, source):
    L = gex.levels(spot, opts)
    ratio = mnq / spot
    cv = lambda q: round(q * ratio, 2)
    bs = L["by_strike"]

    levels = []
    for i, q in enumerate(L["call_walls"]):
        levels.append({"name": "Call Wall" if i == 0 else f"Call Wall {i+1}", "qqq": q, "mnq": cv(q)})
    for i, q in enumerate(L["put_walls"]):
        levels.append({"name": "Put Wall" if i == 0 else f"Put Wall {i+1}", "qqq": q, "mnq": cv(q)})
    levels.append({"name": "King", "qqq": L["king"], "mnq": cv(L["king"])})
    if L["flip"]:
        levels.append({"name": "G-Flip", "qqq": round(L["flip"], 2), "mnq": cv(L["flip"])})
    if L["charm"]:
        levels.append({"name": "Charm", "qqq": L["charm"], "mnq": cv(L["charm"]), "experimental": True})
    if L["vex"]:
        levels.append({"name": "VEX", "qqq": L["vex"], "mnq": cv(L["vex"]), "experimental": True})
    paste = ";".join(f"{l['name']}|{l['mnq']:.2f}|{l['qqq']:.2f}" for l in levels)

    # gamma by strike (millions of dollars per 1% move), strikes within +/-6% of price
    near = sorted(k for k in bs if abs(k - spot) <= 0.06 * spot)
    by_strike = [{"strike": k, "mnq": cv(k), "call": round(bs[k]["call"] / 1e6, 1),
                  "put": round(bs[k]["put"] / 1e6, 1)} for k in near]

    # heat map: net GEX by strike bucket (step 5) x expiry bucket
    # 0d is 0DTE only; 1d is next-day expiry. Mixing them hid expired 0DTE in "1d".
    # Empty weekend/holiday buckets are omitted. A Friday weekly pushed to day 15/16
    # by a holiday (New Year, Christmas) still lands in 2w when 8-14 is vacant.
    present, omitted = heatmap_present(spot, opts)
    skip_zdte = placeholder_zdte(spot, opts)
    centre = round(spot / 5) * 5
    rows = [centre + 5 * s for s in range(8, -9, -1)]
    heat = {
        "expiries": [b[0] for b in present],
        "listed_days": gex.listed_days(opts),
        "omitted": omitted,
        "rows": [],
    }
    for k in rows:
        vals = []
        for _, lo, hi, _hit in present:
            v = sum(
                gex.gex_of(o, spot) for o in opts
                if not (skip_zdte and int(o.get("days", 0) or 0) == 0)
                and lo <= max(o["days"], 0) <= hi
                and k - 2.5 <= o["strike"] < k + 2.5
            )
            vals.append(round(v / 1e6, 1))
        heat["rows"].append({"strike": k, "mnq": cv(k), "values": vals})

    # volatility by expiry (ATM implied vol) and a small surface grid
    by_days = {}
    for o in opts:
        by_days.setdefault(o["days"], []).append(o)
    iv_exp, surface = [], {"strikes": [], "expiries": [], "iv": []}
    days_list = sorted(d for d in by_days if d >= 0)
    usable_days = [d for d in days_list if not gex.iv_group_is_placeholder(by_days[d], spot=spot)]
    pick_src = usable_days or days_list
    pick = pick_src[:: max(1, len(pick_src) // 8)][:9] if pick_src else []
    spots_grid = [round(spot * (0.92 + 0.01 * i), 2) for i in range(17)]
    surface["strikes"] = spots_grid
    skipped_iv = []
    for d in days_list:
        grp = by_days[d]
        if gex.iv_group_is_placeholder(grp, spot=spot):
            skipped_iv.append(d)
            continue
        ks = sorted({o["strike"] for o in grp})
        k0 = min(ks, key=lambda x: abs(x - spot))
        ivs = [o["iv"] for o in grp if o["strike"] == k0]
        iv_exp.append({"days": d, "iv": round(100 * sum(ivs) / len(ivs), 1)})
    for d in pick:
        grp = by_days[d]
        if gex.iv_group_is_placeholder(grp, spot=spot):
            continue
        row = []
        for s in spots_grid:
            near_k = min({o["strike"] for o in grp}, key=lambda x: abs(x - s))
            v = [o["iv"] for o in grp if o["strike"] == near_k]
            # Drop leftover 25% wing stubs so they cannot flatten or spike the surface.
            clean = [x for x in v if not gex.is_yahoo_placeholder_iv(x)]
            use = clean or v
            row.append(round(100 * sum(use) / len(use), 1))
        surface["expiries"].append(d)
        surface["iv"].append(row)
    zdte = gex.zero_dte_status(opts, spot=spot, now=et_now())
    if skipped_iv:
        zdte = dict(zdte)
        zdte["skipped_iv_days"] = skipped_iv

    em_q = L["em"]
    now = et_now()
    return {
        "generated_et": now.strftime("%Y-%m-%d %H:%M"),
        "qqq_price": round(spot, 2), "mnq_price": round(mnq, 2), "ratio": round(ratio, 4),
        "mnq_source": source, "options_used": len(opts),
        "net_gex_billion": round(L["net"] / 1e9, 2),
        "regime": "positive" if L["net"] > 0 else "negative",
        "expected_move_mnq": round(em_q * ratio), "atm_iv_pct": round(L["iv"] * 100, 1),
        "levels": levels, "paste_line": paste,
        "gamma_by_strike": by_strike, "heatmap": heat,
        "iv_by_expiry": iv_exp, "iv_surface": surface,
        "zero_dte": zdte,
        "greek_matrix": gex.greek_matrix(spot, opts),
        "bs_atm": _round_bs(gex.atm_bs_sample(spot, opts)),
        "top_gex": _top_gex(by_strike),
    }


def _round_bs(sample):
    if not sample:
        return None
    out = dict(sample)
    for key in ("T", "sigma", "d1", "d2", "gamma"):
        if key in out and out[key] is not None:
            out[key] = float(f"{out[key]:.8g}")
    return out


def _top_gex(by_strike, n=5):
    ranked = sorted(by_strike, key=lambda r: abs(r["call"] + r["put"]), reverse=True)
    out = []
    for r in ranked[:n]:
        out.append({
            "strike": r["strike"], "mnq": r["mnq"],
            "call": r["call"], "put": r["put"],
            "net": round(r["call"] + r["put"], 1),
        })
    return out


def _bucket_index(days, present):
    d = max(int(days), 0)
    for i, (_name, lo, hi, _hit) in enumerate(present):
        if lo <= d <= hi:
            return i
    return None


def placeholder_zdte(spot, opts):
    """True when same-day contracts exist but Yahoo served a flat 25% IV stub."""
    zdte = [o for o in opts if int(o.get("days", -1)) == 0]
    return bool(zdte) and gex.iv_group_is_placeholder(zdte, spot=spot)


def heatmap_present(spot, opts):
    """Heatmap buckets for this snapshot, dropping placeholder 0DTE so labels stay aligned."""
    present, omitted = gex.heatmap_buckets(opts)
    omitted = list(omitted)
    if placeholder_zdte(spot, opts):
        kept = []
        dropped = False
        for bucket in present:
            if bucket[0] == "0d":
                dropped = True
                omitted.append({"bucket": "0d", "lo": 0, "hi": 0, "reason": "placeholder_iv"})
            else:
                kept.append(bucket)
        if dropped:
            present = kept
    return present, omitted


def compact_contracts(spot, opts):
    """Keep only contracts the browser needs to reprice live BS gamma.

    Filtering matches engine/gex.py: drop zero/negative OI, IV outside
    (IV_MIN, IV_MAX), and placeholder 25% 0DTE rows. When 0DTE is a
    placeholder, the 0d bucket is omitted and remaining bucket_idx values
    are packed so they stay 1-to-1 with expiry_buckets.
    """
    present, _omitted = heatmap_present(spot, opts)
    skip_zdte = placeholder_zdte(spot, opts)
    rows = []
    for o in opts:
        days = int(o.get("days", 0) or 0)
        if skip_zdte and days == 0:
            continue
        oi = gex.finite_number(o.get("oi")) or 0.0
        if not (oi > 0):
            continue
        iv = gex.finite_number(o.get("iv"))
        if iv is None or not (gex.IV_MIN < iv < gex.IV_MAX):
            continue
        if days == 0 and gex.is_yahoo_placeholder_iv(iv):
            continue
        strike = gex.finite_price(o.get("strike"))
        T = gex.finite_number(o.get("T"))
        if strike is None or T is None or T <= 0:
            continue
        idx = _bucket_index(days, present)
        if idx is None:
            continue
        rows.append([
            round(strike, 4),
            float(f"{T:.8g}"),
            float(f"{iv:.6g}"),
            int(round(oi)),
            1 if o.get("call") else 0,
            idx,
        ])
    return present, rows


def build_chain_compact(spot, opts, mnq, now=None):
    """Compact chain for in-browser live Black-Scholes Gamma / Gamma Flip."""
    from datetime import timezone
    now = now or et_now()
    if now.tzinfo is None:
        now = now.replace(tzinfo=gex.ET)
    present, contracts = compact_contracts(spot, opts)
    ratio = mnq / spot
    buckets = [b[0] for b in present]
    return {
        "updated_et": now.strftime("%Y-%m-%d %H:%M"),
        "updated_utc": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "qqq_spot": round(float(spot), 4),
        "mnq_spot": round(float(mnq), 2),
        "ratio": round(float(ratio), 6),
        "r": gex.RATE,
        "expiry_buckets": buckets,
        "contracts": contracts,
    }


def write_chain_compact(spot, opts, mnq, path=None):
    path = path or COMPACT_OUT
    payload = build_chain_compact(spot, opts, mnq)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(payload, f, separators=(",", ":"))
    return payload


def _short_reason(reason, limit=180):
    text = " ".join(str(reason or "options refresh failed").split())
    return text[:limit]


def _read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return None


def stamp_refresh_ok(data, now=None):
    """Mark a successful chain pull so the site can show how old it is."""
    now = now or et_now()
    stamp = now.strftime("%Y-%m-%d %H:%M")
    data["chain_last_good_et"] = data.get("generated_et") or stamp
    data["chain_refresh_attempt_et"] = stamp
    data["chain_refresh_ok"] = True
    data.pop("chain_refresh_error", None)
    data.pop("chain_kept_previous", None)
    return data


def stamp_kept_previous(reason, now=None, levels_path=None, compact_path=None):
    """Keep the last good chain on disk and mark that this refresh failed.

    Never blanks levels or contracts. If there is no previous file, do nothing.
    """
    now = now or et_now()
    stamp = now.strftime("%Y-%m-%d %H:%M")
    why = _short_reason(reason)
    levels_path = levels_path or OUT
    compact_path = compact_path or COMPACT_OUT
    kept = False
    old = _read_json(levels_path)
    if isinstance(old, dict) and old.get("levels"):
        last_good = old.get("chain_last_good_et") or old.get("generated_et") or stamp
        old["chain_last_good_et"] = last_good
        old["chain_refresh_attempt_et"] = stamp
        old["chain_refresh_ok"] = False
        old["chain_kept_previous"] = True
        old["chain_refresh_error"] = why
        with open(levels_path, "w") as f:
            json.dump(old, f, indent=1)
        kept = True
    compact = _read_json(compact_path)
    if isinstance(compact, dict) and compact.get("contracts"):
        last_good = compact.get("chain_last_good_et") or compact.get("updated_et") or stamp
        compact["chain_last_good_et"] = last_good
        compact["chain_refresh_attempt_et"] = stamp
        compact["chain_refresh_ok"] = False
        compact["chain_kept_previous"] = True
        compact["chain_refresh_error"] = why
        with open(compact_path, "w") as f:
            json.dump(compact, f, separators=(",", ":"))
        kept = True
    return kept


def keep_previous(reason):
    print(reason, "- keeping the previous levels.json. The next run will retry.")
    try:
        stamp_kept_previous(reason)
    except Exception as e:
        print("Could not mark chain age:", e)
    return


def last_good_age_min(now=None, levels_path=None):
    """Minutes since the last good levels snapshot, or None if unknown."""
    now = now or et_now()
    data = _read_json(levels_path or OUT)
    if not isinstance(data, dict):
        return None
    stamp = data.get("chain_last_good_et") or data.get("generated_et")
    if not stamp:
        return None
    try:
        generated = datetime.strptime(str(stamp)[:16], "%Y-%m-%d %H:%M")
    except Exception:
        return None
    generated = generated.replace(tzinfo=now.tzinfo)
    return max(0.0, (now - generated).total_seconds() / 60.0)


def main(argv=None, chain_only=False):
    args = list(sys.argv[1:] if argv is None else argv)
    if "--chain-only" in args:
        chain_only = True
    mnq, source = (None, "")
    if "--mnq" in args:
        mnq, source = float(args[args.index("--mnq") + 1]), "typed by hand"
    try:
        spot, opts = gex.load_yahoo()
    except gex.SnapshotRejected as e:
        keep_previous(f"Skipping junk options snapshot: {e}")
        return
    except gex.SpotUnavailable as e:
        keep_previous(f"QQQ spot not available ({e})")
        return
    except Exception as e:
        keep_previous(f"Levels update failed ({e})")
        return
    if gex.finite_price(spot) is None:
        keep_previous("QQQ spot is NaN or missing")
        return
    if not opts:
        keep_previous("No usable options found")
        return
    ok, reason = gex.snapshot_quality(spot, opts)
    if not ok:
        keep_previous(f"Skipping junk options snapshot: {reason}")
        return
    if mnq is None:
        mnq, source = get_mnq()
    if mnq is None and source.startswith("WAIT"):
        keep_previous(source)
        return
    if mnq is None:
        # fall back to the last known ratio so the site never goes blank
        try:
            old = json.load(open(OUT))
            mnq = spot * old["ratio"]
            source = f"fallback: last known ratio ({source})"
        except Exception:
            sys.exit(f"Could not get an MNQ price ({source}). Run with --mnq 28126")
    if gex.finite_price(mnq) is None:
        keep_previous("MNQ price is NaN or missing")
        return
    data = stamp_refresh_ok(build(spot, opts, mnq, source))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(data, f, indent=1)
    try:
        compact = write_chain_compact(spot, opts, mnq)
        compact["chain_last_good_et"] = compact.get("updated_et")
        compact["chain_refresh_attempt_et"] = compact.get("updated_et")
        compact["chain_refresh_ok"] = True
        with open(COMPACT_OUT, "w") as f:
            json.dump(compact, f, separators=(",", ":"))
        print("Wrote", os.path.abspath(COMPACT_OUT), "contracts", len(compact["contracts"]))
    except Exception as e:
        print("Compact chain skipped:", e)
    if chain_only:
        print("Wrote", os.path.abspath(OUT), "(chain-only refresh)")
        print("MNQ price:", data["mnq_price"], "-", data["mnq_source"])
        print(data["paste_line"])
        return
    # keep a daily history for the Scorecard
    hist_path = os.path.join(os.path.dirname(OUT), "history.json")
    try:
        hist = json.load(open(hist_path))
    except Exception:
        hist = []
    snap = {"generated_et": data["generated_et"], "date": data["generated_et"][:10], "mnq": data["mnq_price"],
            "levels": [{"name": l["name"], "mnq": l["mnq"]} for l in data["levels"]]}
    for h in hist:  # older entries had no time stamp: they were made after the close
        h.setdefault("generated_et", h["date"] + " 16:00")
    if not hist or [(l["name"], l["mnq"]) for l in hist[-1]["levels"]] != [(l["name"], l["mnq"]) for l in snap["levels"]]:
        hist.append(snap)
    json.dump(hist[-200:], open(hist_path, "w"), indent=1)
    try:
        import bias
        b = bias.write(data)
        print("Daily bias:", b["bias"], "|", b["expected_day"], "|", b["confidence"], "| news ok:", b["news"]["ok"])
    except Exception as e:
        print("Daily bias skipped:", e)
    try:
        import live
        lv = live.run(data)
        print("Live:", len(lv["sessions"]), "session blocks | headlines:", len(lv["headlines"]), "| trump:", len(lv["trump"]), "|", lv["ok"])
    except Exception as e:
        print("Live notes skipped:", e)
    try:
        import refresh_live
        refresh_live.extra(data)
    except Exception as e:
        print("Calendar/companies skipped:", e)
    print("Wrote", os.path.abspath(OUT))
    print("MNQ price:", data["mnq_price"], "-", data["mnq_source"])
    print(data["paste_line"])
    run_shadow_isolated(spot, opts, mnq, data)


def run_shadow_isolated(spot, opts, mnq, live_data, mnq_bars=None, now=None, shadow_dir=None):
    """A5 shadow test. Any failure is logged and ignored so live levels stay intact."""
    try:
        import shadow_a5
        bars = LAST_MNQ_BARS if mnq_bars is None else mnq_bars
        shadow_a5.run_after_levels(
            spot, opts, mnq, live_data, mnq_bars=bars, now=now, shadow_dir=shadow_dir,
        )
    except Exception as e:
        print("WARNING: A5 shadow test skipped:", e)


if __name__ == "__main__":
    main()
