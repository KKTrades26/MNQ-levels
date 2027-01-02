"""1-week trial: refresh the Yahoo QQQ options chain every 30 minutes.

Runs on GitHub Actions only. Does not fetch news, rewrite history, or run the
A5 shadow test. The 5-minute live job stays separate.

Turn the trial off: set CHAIN_REFRESH_TRIAL to off in
.github/workflows/chain.yml (one switch). After CHAIN_TRIAL_UNTIL the
scheduled job no-ops even if the switch is still on.

  python engine/refresh_chain.py
  python engine/refresh_chain.py --force   # ignore window / trial end
"""
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(__file__))
import gex
import update_levels

# Weekday window, America/New_York. End is 18:20 so a late 18:00 cron still runs.
WINDOW_START_MIN = 6 * 60 + 30
WINDOW_END_MIN = 18 * 60 + 20
FRESH_SKIP_MIN = 20


def trial_enabled(raw=None):
    val = os.environ.get("CHAIN_REFRESH_TRIAL", "on") if raw is None else raw
    return str(val).strip().lower() in ("1", "on", "true", "yes")


def trial_until(raw=None):
    text = os.environ.get("CHAIN_TRIAL_UNTIL", "2027-01-09") if raw is None else raw
    text = str(text or "").strip()
    if not text:
        return None
    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").date()
    except Exception:
        return None


def is_closed_holiday(day):
    try:
        import econ
        closed = {h["date"] for h in econ.us_market_holidays(day.year) if h.get("kind") == "closed"}
        return day.isoformat() in closed or day in closed
    except Exception:
        return False


def in_refresh_window(now=None):
    now = gex.now_et(now)
    if now.weekday() >= 5:
        return False
    if is_closed_holiday(now.date()):
        return False
    mins = now.hour * 60 + now.minute
    return WINDOW_START_MIN <= mins <= WINDOW_END_MIN


def trial_open(now=None, enabled=None, until=None):
    now = gex.now_et(now)
    if enabled is None:
        enabled = trial_enabled()
    if not enabled:
        return False, "trial switch is off"
    end = trial_until() if until is None else until
    if end is not None and now.date() > end:
        return False, f"trial ended on {end.isoformat()}"
    return True, "ok"


def should_skip_fresh(now=None, max_age_min=FRESH_SKIP_MIN):
    """Skip a second Yahoo pull when the last good chain is still fresh."""
    now = gex.now_et(now)
    data = update_levels._read_json(update_levels.OUT)
    if not isinstance(data, dict):
        return False
    if data.get("chain_refresh_ok") is False:
        return False
    age = update_levels.last_good_age_min(now=now)
    return age is not None and age < max_age_min


def run(now=None, force=False, pull=None):
    now = gex.now_et(now)
    if not force:
        ok, why = trial_open(now=now)
        if not ok:
            print("Chain refresh skipped:", why)
            return "skipped"
        if not in_refresh_window(now):
            print("Chain refresh skipped: outside weekday 6:30 AM-6:00 PM ET window")
            return "skipped"
        if should_skip_fresh(now=now):
            print("Chain refresh skipped: last good chain is still fresh")
            return "skipped"
    print("Chain refresh starting", now.strftime("%Y-%m-%d %H:%M"), "ET")
    if pull is None:
        update_levels.main(["--chain-only"], chain_only=True)
    else:
        pull()
    return "ran"


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    force = "--force" in args
    run(force=force)


if __name__ == "__main__":
    main()
