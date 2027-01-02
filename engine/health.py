"""
Fail loudly when the calendar is missing Forex Factory high-impact USD events,
when news/live.json is stale, or when MNQ prices/sessions are missing or stale.
Run after the live job: python engine/health.py
"""
import json
import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))

import econ  # noqa: E402
import mnq_feed  # noqa: E402

ET = ZoneInfo("America/New_York")
DATA = os.path.join(ROOT, "docs", "data")
NEWS_STALE_MIN = 20
CAL_STALE_MIN = 30
PRICE_STALE_MIN = 25
BAR_STALE_MIN = 20


def parse_et(stamp):
    if not stamp:
        return None
    text = str(stamp).strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text[:19], fmt).replace(tzinfo=ET)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(str(stamp))
        return dt if dt.tzinfo else dt.replace(tzinfo=ET)
    except Exception:
        return None


def age_minutes(stamp, now=None):
    now = now or datetime.now(ET)
    dt = parse_et(stamp)
    if dt is None:
        return None
    return (now - dt.astimezone(ET)).total_seconds() / 60.0


def load_json(name):
    path = os.path.join(DATA, name)
    with open(path) as f:
        return json.load(f)


def check_calendar(now=None, ff_events=None, calendar=None):
    now = now or datetime.now(ET)
    calendar = calendar if calendar is not None else load_json("calendar.json")
    problems = []
    age = age_minutes(calendar.get("updated_et"), now)
    if age is None:
        problems.append("calendar.json has no readable updated_et")
    elif age > CAL_STALE_MIN:
        problems.append(f"calendar.json is stale ({age:.0f} min old, updated_et={calendar.get('updated_et')})")
    if ff_events is None:
        try:
            ff_events = econ.fetch_ff_high(now)
        except Exception as ex:
            problems.append(f"could not read Forex Factory high-impact feed: {ex}")
            return problems
    needed = [e for e in ff_events if econ.in_session_window(e["dt"])]
    missing = econ.calendar_covers(calendar.get("events") or [], needed)
    for e in missing:
        problems.append(
            "calendar.json is missing Forex Factory high-impact event: "
            f"{e['title']} at {e['dt'].strftime('%Y-%m-%d %-I:%M %p')} ET"
        )
    return problems


def check_news(now=None, live=None, max_age_min=NEWS_STALE_MIN):
    now = now or datetime.now(ET)
    live = live if live is not None else load_json("live.json")
    problems = []
    age = age_minutes(live.get("updated_et"), now)
    if age is None:
        problems.append("live.json has no readable updated_et")
    elif age > max_age_min:
        problems.append(f"news is stale ({age:.0f} min old, updated_et={live.get('updated_et')})")
    ok = live.get("ok") or {}
    if ok.get("headlines") is False:
        problems.append("headline feeds failed on the last live update")
    feeds = ok.get("feeds") or {}
    dead = [name for name, up in feeds.items() if not up]
    if feeds and len(dead) == len(feeds):
        problems.append("every headline feed is dead: " + ", ".join(dead))
    elif dead:
        print("warning: dead headline feeds:", ", ".join(dead))
    dropped = live.get("dropped_important")
    if dropped:
        problems.append(f"important news dropped with no safe short summary ({dropped})")
    return problems


def check_prices(now=None, live=None, score=None, max_price_age_min=PRICE_STALE_MIN, max_bar_age_min=BAR_STALE_MIN):
    now = now or datetime.now(ET)
    live = live if live is not None else load_json("live.json")
    problems = []
    sessions = live.get("sessions") or []
    bar_stamp_closed = live.get("last_bar_et") or live.get("sessions_updated_et")
    bar_dt_closed = parse_et(bar_stamp_closed) if bar_stamp_closed else None
    if bar_dt_closed is not None and not mnq_feed.bar_in_session(bar_dt_closed):
        problems.append(f"live.json last_bar_et is outside Globex hours ({bar_stamp_closed})")
    price_stamp_closed = live.get("last_price_et")
    price_dt_closed = parse_et(price_stamp_closed) if price_stamp_closed else None
    if (
        price_dt_closed is not None
        and not mnq_feed.date_only_midnight(price_stamp_closed)
        and not mnq_feed.bar_in_session(price_dt_closed)
    ):
        problems.append(f"live.json last_price_et is outside Globex hours ({price_stamp_closed})")
    if live.get("sessions_closed") and any(s.get("live") for s in sessions):
        problems.append("live.json marks a closed session note as live")
    if score is None:
        try:
            score = load_json("score.json")
        except Exception:
            score = None
    if score:
        score_dt = parse_et(score.get("updated_et"))
        if score_dt is not None and not mnq_feed.bar_in_session(score_dt):
            problems.append(f"score.json updated_et is outside Globex hours ({score.get('updated_et')})")
    if not mnq_feed.freshness_required(now):
        if not sessions and live.get("last_bar_et"):
            problems.append("live.json has empty sessions after the last trading session")
        return problems
    if not sessions:
        problems.append("live.json has empty sessions while MNQ futures are trading")
    ok = live.get("ok") or {}
    if ok.get("prices") is False and not live.get("sessions_kept"):
        problems.append("live.json ok.prices is false")
    bar_stamp = live.get("last_bar_et") or live.get("sessions_updated_et")
    bar_age = age_minutes(bar_stamp, now) if bar_stamp else None
    if not bar_stamp:
        problems.append("live.json has no last_bar_et / sessions timestamp")
    elif bar_age is None:
        problems.append("live.json last_bar_et is unreadable")
    else:
        bar_dt = parse_et(bar_stamp)
        if bar_dt is not None and not mnq_feed.bar_in_session(bar_dt):
            problems.append(f"live.json last_bar_et is outside Globex hours ({bar_stamp})")
        elif bar_age > max_bar_age_min:
            problems.append(f"MNQ session bars are stale ({bar_age:.0f} min old, last_bar_et={bar_stamp})")
    price_stamp = live.get("last_price_et")
    price_age = None
    price_ts = live.get("last_price_ts")
    midnight_price = mnq_feed.date_only_midnight(price_stamp) or mnq_feed.date_only_midnight(
        datetime.fromtimestamp(float(price_ts), ET) if isinstance(price_ts, (int, float)) else None
    )
    near_midnight = now.hour == 0 or (now.hour == 23 and now.minute >= 40)
    if midnight_price and not near_midnight:
        # CNBC settlement stamps last_time as YYYY-MM-DD 00:00. Use the bar clock.
        price_stamp = live.get("last_bar_et") or price_stamp
        price_age = age_minutes(price_stamp, now) if price_stamp else None
    elif price_ts is not None:
        price_age = mnq_feed.age_minutes(price_ts, now)
    elif price_stamp:
        price_age = age_minutes(price_stamp, now)
    if live.get("last_price") is None and price_stamp is None and live.get("last_price_ts") is None:
        problems.append("live.json has no last MNQ price timestamp")
    elif price_age is None:
        problems.append("live.json last MNQ price timestamp is unreadable")
    elif price_age > max_price_age_min:
        problems.append(
            f"MNQ price is stale ({price_age:.0f} min old, last_price_et={price_stamp or live.get('last_price_ts')})"
        )
    if score:
        score_age = age_minutes(score.get("updated_et"), now)
        if score_age is not None and score_age > max_bar_age_min:
            problems.append(f"score.json is stale ({score_age:.0f} min old, updated_et={score.get('updated_et')})")
    return problems


def main(now=None):
    now = now or datetime.now(ET)
    problems = check_calendar(now) + check_news(now) + check_prices(now)
    if problems:
        print("HEALTH CHECK FAILED")
        for p in problems:
            print(" -", p)
        return 1
    print("HEALTH CHECK OK", now.strftime("%Y-%m-%d %H:%M"), "ET")
    return 0


if __name__ == "__main__":
    sys.exit(main())
