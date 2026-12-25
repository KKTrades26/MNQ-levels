"""Isolated 60-day Formula A5 shadow test.

Runs at the end of the live levels job. Writes only under docs/data/shadow/.
A failure here must never change docs/data/levels.json or fail the live run.

Scoring reuses MNQ 1-minute bars already fetched by update_levels.get_mnq()
(MNQ=F, period 5d, interval 1m). No extra network calls.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import formula_a5

ET = ZoneInfo("America/New_York")
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SHADOW_DIR = os.path.join(ROOT, "docs", "data", "shadow")
LEVELS_A5 = os.path.join(SHADOW_DIR, "levels_a5.json")
SCORE_LOG = os.path.join(SHADOW_DIR, "score_log.jsonl")
A5_SOURCE_FILES = (
    os.path.join("engine", "formula_a5.py"),
    os.path.join("engine", "shadow_a5.py"),
)
ROLL_JUMP = 0.01  # same |next_ratio/ratio - 1| > 1% filter as grok/gex-backtest
TOUCH_PRIMARY = 25.0
TOUCH_SECONDARY = 10.0
KING_PIN_PCT = 0.005
TARGET_DAYS = 60


def now_et(now=None):
    if now is None:
        return datetime.now(ET)
    if now.tzinfo is None:
        return now.replace(tzinfo=ET)
    return now.astimezone(ET)


def run_type_from_et(now=None):
    """Tag the levels run from the ET hour.

    The scheduled evening jobs are 22:00 and 22:30 UTC, which is 17:00/17:30 ET
    in winter and 18:00/18:30 ET in summer. Hour >= 16 is the 5pm family so
    both DST cases tag cleanly. Hour < 12 is the morning job.
    """
    now = now_et(now)
    if now.hour >= 16:
        return "5pm"
    if now.hour < 12:
        return "morning"
    return "other"


def _closed_holidays(year):
    try:
        import econ
        return {h["date"] for h in econ.us_market_holidays(year) if h.get("kind") == "closed"}
    except Exception:
        return set()


def is_weekend(d):
    return d.weekday() >= 5


def is_market_holiday(d):
    """NYSE full close. Early-close sessions still trade and are kept."""
    return d in _closed_holidays(d.year) or d in _closed_holidays(d.year - 1) or d in _closed_holidays(d.year + 1)


def is_trading_day(d):
    return (not is_weekend(d)) and (not is_market_holiday(d))


def next_trading_day(d):
    nxt = d + timedelta(days=1)
    while not is_trading_day(nxt):
        nxt += timedelta(days=1)
    return nxt


def is_roll_seam(ratio, next_ratio):
    """Exact backtest filter: abs(next_ratio / ratio - 1) > 1%."""
    try:
        r0 = float(ratio)
        r1 = float(next_ratio)
    except (TypeError, ValueError):
        return False
    if r0 <= 0 or r1 <= 0 or not math.isfinite(r0) or not math.isfinite(r1):
        return False
    return abs(r1 / r0 - 1.0) > ROLL_JUMP


def a5_code_sha():
    """SHA-256 of the A5 source file contents.

    GitHub Actions checks out with fetch-depth 1, so `git log -- <file>` would
    return HEAD on every bot commit. Hashing the files is independent of clone
    depth and changes only when the A5 code itself changes.
    """
    h = hashlib.sha256()
    for rel in A5_SOURCE_FILES:
        path = os.path.join(ROOT, rel)
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        try:
            with open(path, "rb") as f:
                h.update(f.read())
        except Exception:
            h.update(b"missing")
        h.update(b"\0")
    return "sha256:" + h.hexdigest()


def chain_quality_counts(opts):
    """Total chain rows vs rows kept after the A5 IV/OI filters."""
    contract_count = len(opts or [])
    iv_filtered_count = 0
    for o in opts or []:
        try:
            iv = float(o["iv"])
            oi = float(o["oi"])
            strike = float(o["strike"])
        except (KeyError, TypeError, ValueError):
            continue
        if 0.05 < iv < 3.0 and oi > 0 and strike > 0:
            iv_filtered_count += 1
    return contract_count, iv_filtered_count


def live_levels_from_payload(live_data):
    by = {row.get("name"): row for row in (live_data or {}).get("levels") or []}

    def mnq(name):
        row = by.get(name) or {}
        v = row.get("mnq")
        try:
            x = float(v)
        except (TypeError, ValueError):
            return None
        return x if math.isfinite(x) else None

    return {
        "cw1": mnq("Call Wall"),
        "pw1": mnq("Put Wall"),
        "king": mnq("King"),
        "flip": mnq("G-Flip"),
        "charm": mnq("Charm"),
        "vex": mnq("VEX"),
        "em": (live_data or {}).get("expected_move_mnq"),
    }


def score_wall(side, level, high, low, close, touch):
    """Backtest hit rule: Call Wall touched if high >= wall - touch, held if close <= wall.
    Put Wall touched if low <= wall + touch, held if close >= wall.
    """
    if level is None or high is None or low is None or close is None:
        return {"touched": False, "held": False, "bounce": None, "level": level}
    level = float(level)
    high, low, close = float(high), float(low), float(close)
    if side == "CW":
        touched = high >= level - touch
        held = bool(touched and close <= level)
        bounce = (level - close) if touched else None
    else:
        touched = low <= level + touch
        held = bool(touched and close >= level)
        bounce = (close - level) if touched else None
    return {
        "touched": bool(touched),
        "held": held,
        "bounce": None if bounce is None else round(float(bounce), 2),
        "level": round(level, 2),
    }


def score_walls(levels, ohlc, touch):
    cw = score_wall("CW", (levels or {}).get("cw1"), ohlc.get("high"), ohlc.get("low"), ohlc.get("close"), touch)
    pw = score_wall("PW", (levels or {}).get("pw1"), ohlc.get("high"), ohlc.get("low"), ohlc.get("close"), touch)
    events = []
    if cw["touched"]:
        events.append(cw)
    if pw["touched"]:
        events.append(pw)
    n = len(events)
    held = sum(1 for e in events if e["held"])
    return {
        "cw1": cw,
        "pw1": pw,
        "n": n,
        "held": held,
        "rate": (held / n) if n else None,
    }


def score_king(levels, ohlc, spot_mnq):
    king = (levels or {}).get("king")
    close = (ohlc or {}).get("close")
    if king is None or close is None or not spot_mnq:
        return {"king": king, "close": close, "distance": None, "hit_0_5pct": None}
    dist = abs(float(close) - float(king))
    hit = dist / float(spot_mnq) <= KING_PIN_PCT
    return {
        "king": round(float(king), 2),
        "close": round(float(close), 2),
        "distance": round(dist, 2),
        "hit_0_5pct": bool(hit),
    }


def _bars_frame(bars):
    if bars is None:
        return None
    try:
        if len(bars) == 0:
            return None
    except Exception:
        return None
    df = bars
    try:
        idx = df.index
        if getattr(idx, "tz", None) is not None:
            df = df.copy()
            df.index = idx.tz_convert(ET)
    except Exception:
        pass
    return df


def _day_rows(df, session_date):
    rows = []
    for ts, row in df.iterrows():
        try:
            d = ts.date() if hasattr(ts, "date") else None
        except Exception:
            d = None
        if d == session_date:
            rows.append((ts, row))
    return rows


def _ohlc_from_rows(rows, session_date, window, prefer_1559=False):
    if not rows:
        return None

    def col(row, name, fallback="Close"):
        try:
            v = row[name]
        except Exception:
            v = row[fallback] if fallback in row else None
        try:
            x = float(v)
        except (TypeError, ValueError):
            return None
        return x if math.isfinite(x) else None

    highs, lows, opens, closes = [], [], [], []
    close_1559 = None
    for ts, row in rows:
        h, l, o, c = col(row, "High"), col(row, "Low"), col(row, "Open"), col(row, "Close")
        if h is not None:
            highs.append(h)
        if l is not None:
            lows.append(l)
        if o is not None:
            opens.append(o)
        if c is not None:
            closes.append(c)
        if prefer_1559 and ts.hour == 15 and ts.minute == 59 and c is not None:
            close_1559 = c
    if not highs or not lows or not closes:
        return None
    return {
        "date": session_date.isoformat(),
        "window": window,
        "open": round(opens[0], 2) if opens else round(closes[0], 2),
        "high": round(max(highs), 2),
        "low": round(min(lows), 2),
        "close": round(close_1559 if close_1559 is not None else closes[-1], 2),
        "source": "MNQ=F 1m bars already fetched by the levels job",
        "bars": len(rows),
    }


def session_ohlc_from_bars(bars, session_date):
    """Cash-session OHLC (09:30-16:00 ET) from bars the levels job already fetched.

    Close prefers the 15:59 bar, matching the live job's 3:59 PM MNQ print.
    This is the primary scoring window for the pass rule.
    """
    df = _bars_frame(bars)
    if df is None:
        return None
    rth = []
    for ts, row in _day_rows(df, session_date):
        mins = ts.hour * 60 + ts.minute
        if 9 * 60 + 30 <= mins < 16 * 60:
            rth.append((ts, row))
    return _ohlc_from_rows(rth, session_date, "cash_0930_1600_et", prefer_1559=True)


def full_day_ohlc_from_bars(bars, session_date):
    """Full calendar-day OHLC from the same already-fetched 1-minute bars.

    Logged next to the cash-session OHLC so the pass rule can be sanity-checked
    against a Globex-style day. Not used for the locked pass rule.
    """
    df = _bars_frame(bars)
    if df is None:
        return None
    return _ohlc_from_rows(_day_rows(df, session_date), session_date, "full_day_et", prefer_1559=False)


def session_complete(session_date, now=None):
    now = now_et(now)
    if now.date() > session_date:
        return True
    if now.date() == session_date and now.hour >= 16:
        return True
    return False


def _read_log(path=SCORE_LOG):
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def _append_log(record, path=SCORE_LOG):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(record, separators=(",", ":")) + "\n")


def _snapshot_key(rec):
    return (rec.get("date"), rec.get("run_type"))


def already_logged(records, date_str, run_type):
    for rec in records:
        if rec.get("type") == "snapshot" and rec.get("date") == date_str and rec.get("run_type") == run_type:
            return True
    return False


def scored_keys(records):
    keys = set()
    for rec in records:
        if rec.get("type") in ("score", "skip"):
            keys.add((rec.get("snapshot_date"), rec.get("run_type", "5pm")))
    return keys


def ratio_on_date(records, session_date, current_ratio=None, current_date=None):
    want = session_date.isoformat() if hasattr(session_date, "isoformat") else str(session_date)
    five = None
    any_snap = None
    for rec in records:
        if rec.get("type") != "snapshot" or rec.get("date") != want:
            continue
        any_snap = rec.get("ratio")
        if rec.get("run_type") == "5pm":
            five = rec.get("ratio")
    if five is not None:
        return five
    if any_snap is not None:
        return any_snap
    if current_date is not None and str(current_date) == want:
        return current_ratio
    return current_ratio


def build_snapshot(spot, opts, mnq, live_data, now=None, a5_sha=None):
    now = now_et(now)
    run_type = run_type_from_et(now)
    ratio = float(mnq) / float(spot)
    trading = is_trading_day(now.date())
    # After the close A5 uses 1-14 DTE; intraday / morning uses 0-14 DTE.
    min_dte = 0 if run_type == "morning" else 1
    a5 = formula_a5.compute_a5_levels(spot, mnq, opts, min_dte=min_dte, ratio=ratio)
    live = live_levels_from_payload(live_data)
    eligible = bool(run_type == "5pm" and trading and a5 and a5.get("cw1") is not None and a5.get("pw1") is not None)
    utc = now.astimezone(timezone.utc)
    contract_count, iv_filtered_count = chain_quality_counts(opts)
    snap = {
        "type": "snapshot",
        "timestamp_utc": utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "timestamp_et": now.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "date": now.date().isoformat(),
        "run_type": run_type,
        "spot_qqq": round(float(spot), 4),
        "spot_mnq": round(float(mnq), 4),
        "ratio": round(ratio, 6),
        "live_version": formula_a5.LIVE_VERSION,
        "a5_version": formula_a5.A5_VERSION,
        "a5_code_sha": a5_sha or a5_code_sha(),
        "eligible_for_scoring": eligible,
        "scored": False,
        "live": live,
        "a5": a5,
        "options_used": len(opts or []),
        "contract_count": contract_count,
        "iv_filtered_count": iv_filtered_count,
        "min_dte": min_dte,
    }
    if not trading:
        snap["skip_reason"] = "weekend" if is_weekend(now.date()) else "holiday"
        snap["eligible_for_scoring"] = False
    elif run_type != "5pm":
        snap["skip_reason"] = "not_5pm"
    return snap


def _score_one(snap, ohlc, next_ratio, scored_session, ohlc_full_day=None):
    live_25 = score_walls(snap.get("live"), ohlc, TOUCH_PRIMARY)
    a5_25 = score_walls(snap.get("a5"), ohlc, TOUCH_PRIMARY)
    live_10 = score_walls(snap.get("live"), ohlc, TOUCH_SECONDARY)
    a5_10 = score_walls(snap.get("a5"), ohlc, TOUCH_SECONDARY)
    rec = {
        "type": "score",
        "snapshot_date": snap["date"],
        "run_type": snap.get("run_type", "5pm"),
        "scored_session": scored_session,
        "scoring_window": "cash_0930_1600_et",
        "a5_code_sha": snap.get("a5_code_sha"),
        "ohlc": ohlc,
        "ohlc_cash": ohlc,
        "ohlc_full_day": ohlc_full_day,
        "ratio": snap.get("ratio"),
        "next_ratio": next_ratio,
        "live_25": live_25,
        "a5_25": a5_25,
        "live_10": live_10,
        "a5_10": a5_10,
        "live_king": score_king(snap.get("live"), ohlc, snap.get("spot_mnq")),
        "a5_king": score_king(snap.get("a5"), ohlc, snap.get("spot_mnq")),
        "counts_toward_60": True,
        "scored": True,
    }
    if ohlc_full_day:
        rec["live_25_full_day"] = score_walls(snap.get("live"), ohlc_full_day, TOUCH_PRIMARY)
        rec["a5_25_full_day"] = score_walls(snap.get("a5"), ohlc_full_day, TOUCH_PRIMARY)
        rec["live_10_full_day"] = score_walls(snap.get("live"), ohlc_full_day, TOUCH_SECONDARY)
        rec["a5_10_full_day"] = score_walls(snap.get("a5"), ohlc_full_day, TOUCH_SECONDARY)
    return rec


def score_pending(records, bars, now=None, current_ratio=None):
    """Score unscored eligible 5pm snapshots whose next session is complete."""
    now = now_et(now)
    done = scored_keys(records)
    new_records = []
    for snap in records:
        if snap.get("type") != "snapshot":
            continue
        if snap.get("run_type") != "5pm" or not snap.get("eligible_for_scoring"):
            continue
        key = (snap.get("date"), "5pm")
        if key in done:
            continue
        try:
            snap_day = date.fromisoformat(snap["date"])
        except Exception:
            continue
        if not is_trading_day(snap_day):
            rec = {
                "type": "skip",
                "snapshot_date": snap["date"],
                "run_type": "5pm",
                "skip_reason": "weekend" if is_weekend(snap_day) else "holiday",
                "counts_toward_60": False,
                "scored": False,
            }
            new_records.append(rec)
            done.add(key)
            continue
        nxt = next_trading_day(snap_day)
        if not session_complete(nxt, now):
            continue
        ohlc = session_ohlc_from_bars(bars, nxt)
        if ohlc is None:
            continue
        ohlc_full_day = full_day_ohlc_from_bars(bars, nxt)
        nxt_ratio = ratio_on_date(records + new_records, nxt, current_ratio=current_ratio, current_date=now.date())
        if is_roll_seam(snap.get("ratio"), nxt_ratio):
            rec = {
                "type": "skip",
                "snapshot_date": snap["date"],
                "run_type": "5pm",
                "scored_session": nxt.isoformat(),
                "skip_reason": "roll_seam",
                "ratio": snap.get("ratio"),
                "next_ratio": nxt_ratio,
                "ohlc": ohlc,
                "ohlc_cash": ohlc,
                "ohlc_full_day": ohlc_full_day,
                "counts_toward_60": False,
                "scored": False,
            }
            new_records.append(rec)
            done.add(key)
            continue
        rec = _score_one(snap, ohlc, nxt_ratio, nxt.isoformat(), ohlc_full_day=ohlc_full_day)
        new_records.append(rec)
        done.add(key)
    return new_records


def run_after_levels(spot, opts, mnq, live_data, mnq_bars=None, now=None, shadow_dir=None):
    """Compute A5, write the snapshot, score pending 5pm rows. Isolated caller wraps this."""
    now = now_et(now)
    out_dir = shadow_dir or SHADOW_DIR
    levels_path = os.path.join(out_dir, "levels_a5.json")
    log_path = os.path.join(out_dir, "score_log.jsonl")
    os.makedirs(out_dir, exist_ok=True)

    snap = build_snapshot(spot, opts, mnq, live_data, now=now)
    with open(levels_path, "w") as f:
        json.dump(snap, f, indent=1)

    records = _read_log(log_path)
    if not already_logged(records, snap["date"], snap["run_type"]):
        _append_log(snap, log_path)
        records.append(snap)
    else:
        print("Shadow A5: snapshot already logged for", snap["date"], snap["run_type"])

    current_ratio = float(mnq) / float(spot) if spot else None
    scored = score_pending(records, mnq_bars, now=now, current_ratio=current_ratio)
    for rec in scored:
        _append_log(rec, log_path)
    print(
        "Shadow A5:",
        snap["run_type"],
        snap["date"],
        "| eligible:",
        snap["eligible_for_scoring"],
        "| scored this run:",
        len(scored),
        "| sha:",
        (snap.get("a5_code_sha") or "")[:19],
    )
    return snap
