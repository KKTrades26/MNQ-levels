"""
1-week trial: refresh the Yahoo QQQ options chain that feeds GEX and the
volatility surface. Writes docs/data/levels.json and chain_compact.json only.

Does not rewrite news, calendar, score history, or the A5 shadow files.
The 5-minute live job still owns price/news. The 3x daily Update levels job
still owns history, bias rebuild extras, and the A5 shadow snapshot.

Turn the trial off with OPTIONS_CHAIN_30M_TRIAL=off (see the workflow file).
"""
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(__file__))
import gex
import update_levels

# Weekdays, 6:30 AM through 6:00 PM America/New_York.
WINDOW_START_MIN = 6 * 60 + 30
WINDOW_END_MIN = 18 * 60
DEFAULT_TRIAL_UNTIL = "2027-01-09"


def trial_switch_on(value=None):
    raw = os.environ.get("OPTIONS_CHAIN_30M_TRIAL", "on") if value is None else value
    return str(raw).strip().lower() in ("1", "on", "true", "yes")


def trial_until_date(value=None):
    raw = os.environ.get("OPTIONS_CHAIN_30M_TRIAL_UNTIL", DEFAULT_TRIAL_UNTIL) if value is None else value
    try:
        return datetime.strptime(str(raw).strip()[:10], "%Y-%m-%d").date()
    except Exception:
        return datetime.strptime(DEFAULT_TRIAL_UNTIL, "%Y-%m-%d").date()


def in_refresh_window(now=None):
    now = gex.now_et(now)
    if now.weekday() >= 5:
        return False
    mins = now.hour * 60 + now.minute
    return WINDOW_START_MIN <= mins <= WINDOW_END_MIN


def trial_active(now=None, switch=None, until=None):
    now = gex.now_et(now)
    if not trial_switch_on(switch):
        return False, "trial switch is off"
    end = trial_until_date(until)
    if now.date() > end:
        return False, f"trial ended on {end.isoformat()}"
    return True, "ok"


def scheduled_run():
    return os.environ.get("GITHUB_EVENT_NAME", "") == "schedule"


def refresh_chain(
    now=None,
    load_fn=None,
    mnq=None,
    source="",
    levels_path=None,
    compact_path=None,
    force=False,
):
    """Pull the chain and rewrite GEX files. Keep the last good snapshot on failure."""
    now = gex.now_et(now)
    levels_path = levels_path or update_levels.OUT
    compact_path = compact_path or update_levels.COMPACT_OUT

    if not force:
        active, why = trial_active(now)
        if not active:
            print("Skipping chain refresh:", why)
            return {"ok": True, "skipped": True, "reason": why}
        if scheduled_run() and not in_refresh_window(now):
            print("Skipping chain refresh: outside weekday 6:30 AM-6:00 PM ET window")
            return {"ok": True, "skipped": True, "reason": "outside window"}

    try:
        if load_fn:
            try:
                spot, opts = load_fn(now=now)
            except TypeError:
                spot, opts = load_fn()
        else:
            spot, opts = gex.load_yahoo()
    except gex.SnapshotRejected as e:
        update_levels.keep_previous(
            f"Skipping junk options snapshot: {e}",
            levels_path=levels_path, compact_path=compact_path, now=now,
        )
        return {"ok": False, "kept_previous": True, "reason": str(e)}
    except gex.SpotUnavailable as e:
        update_levels.keep_previous(
            f"QQQ spot not available ({e})",
            levels_path=levels_path, compact_path=compact_path, now=now,
        )
        return {"ok": False, "kept_previous": True, "reason": str(e)}
    except Exception as e:
        update_levels.keep_previous(
            f"Chain refresh failed ({e})",
            levels_path=levels_path, compact_path=compact_path, now=now,
        )
        return {"ok": False, "kept_previous": True, "reason": str(e)}

    if gex.finite_price(spot) is None:
        update_levels.keep_previous(
            "QQQ spot is NaN or missing",
            levels_path=levels_path, compact_path=compact_path, now=now,
        )
        return {"ok": False, "kept_previous": True, "reason": "QQQ spot is NaN or missing"}
    if not opts:
        update_levels.keep_previous(
            "No usable options found",
            levels_path=levels_path, compact_path=compact_path, now=now,
        )
        return {"ok": False, "kept_previous": True, "reason": "No usable options found"}
    ok, reason = gex.snapshot_quality(spot, opts)
    if not ok:
        update_levels.keep_previous(
            f"Skipping junk options snapshot: {reason}",
            levels_path=levels_path, compact_path=compact_path, now=now,
        )
        return {"ok": False, "kept_previous": True, "reason": reason}

    if mnq is None:
        mnq, source = update_levels.get_mnq()
    if mnq is None and str(source).startswith("WAIT"):
        update_levels.keep_previous(
            source,
            levels_path=levels_path, compact_path=compact_path, now=now,
        )
        return {"ok": False, "kept_previous": True, "reason": source}
    if mnq is None:
        try:
            old = json.load(open(levels_path))
            mnq = spot * old["ratio"]
            source = f"fallback: last known ratio ({source})"
        except Exception:
            update_levels.keep_previous(
                f"Could not get an MNQ price ({source})",
                levels_path=levels_path, compact_path=compact_path, now=now,
            )
            return {"ok": False, "kept_previous": True, "reason": "MNQ price missing"}
    if gex.finite_price(mnq) is None:
        update_levels.keep_previous(
            "MNQ price is NaN or missing",
            levels_path=levels_path, compact_path=compact_path, now=now,
        )
        return {"ok": False, "kept_previous": True, "reason": "MNQ price is NaN or missing"}

    data = update_levels.build(spot, opts, mnq, source)
    data["generated_et"] = now.strftime("%Y-%m-%d %H:%M")
    data["last_refresh_attempt_et"] = data["generated_et"]
    os.makedirs(os.path.dirname(levels_path) or ".", exist_ok=True)
    with open(levels_path, "w") as f:
        json.dump(data, f, indent=1)
    compact = update_levels.build_chain_compact(spot, opts, mnq, now=now)
    with open(compact_path, "w") as f:
        json.dump(compact, f, separators=(",", ":"))
    print("Wrote", os.path.abspath(levels_path))
    print("Wrote", os.path.abspath(compact_path), "contracts", len(compact["contracts"]))
    print("MNQ price:", data["mnq_price"], "-", data["mnq_source"])
    return {"ok": True, "kept_previous": False, "generated_et": data["generated_et"]}


def main():
    result = refresh_chain()
    if result.get("skipped"):
        return
    if not result.get("ok"):
        # Keep the Action green: last good chain is still on disk.
        print("Kept last good chain:", result.get("reason"))
        return


if __name__ == "__main__":
    main()
