"""
Builds docs/data/calendar.json (Economic calendar page) and keeps docs/data/reactions.json
(how many MNQ points price moved in the 5 minutes after each report, saved every time).
Source: TradingView's public calendar feed (has Actual numbers), merged with High-impact
USD Forex Factory events so red-folder releases TradingView misses still show up.
If one feed fails, the other feed's events are kept. If both fail, the previous calendar stays.
Only US reports that can move MNQ. No overnight Asia/Europe events.
"""
import json, os, re, urllib.request
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

D = os.path.join(os.path.dirname(__file__), "..", "docs", "data")
ET = ZoneInfo("America/New_York")
KEEP = ["non-farm", "nonfarm", "payroll", "cpi", "ppi", "pce", "fomc", "fed ", "powell", "jobless", "claims", "unemployment",
        "retail sales", "gdp", "ism", "jolts", "consumer confidence", "sentiment", "adp", "durable", "housing starts",
        "existing home", "new home", "philadelphia", "empire", "interest rate", "employment"]
SKIP = ["auction", "allotted", "bid-to-cover", "machinery", "chicago", "employment change weekly", "api ", "baker", "total accepted", "mom ex", "building permits", "housing starts mom"]
LOWER_BETTER = ["unemployment", "claims", "cpi", "ppi", "pce", "price index", "inflation", "deficit"]
WHY = [("non-farm", "Jobs report. One of the biggest movers of the month."), ("payroll", "Jobs report. One of the biggest movers of the month."),
       ("cpi", "Inflation report. Changes what people expect the Fed to do."), ("ppi", "Wholesale inflation. Can move price if it surprises."),
       ("pce", "The Fed's favorite inflation number."), ("fomc", "The Fed's rate decision or minutes. Big mover."),
       ("powell", "The Fed chair speaking. Every word can move price."), ("jobless", "Weekly jobs number. Small unless it surprises."),
       ("claims", "Weekly jobs number. Small unless it surprises."), ("retail sales", "How much people spent. Shows if the economy is strong."),
       ("gdp", "Size of the economy. Moves price if far from forecast."), ("ism", "Business health survey. Can move price on a surprise."),
       ("jolts", "Job openings. Watched by the Fed."), ("consumer confidence", "How people feel about spending."),
       ("sentiment", "How people feel about spending."), ("adp", "Private jobs estimate. Often moves before the official jobs report.")]


def why(t):
    t = t.lower()
    return next((v for k, v in WHY if k in t), "US economic report. It can move price at the release.")


def easter_date(year):
    """Anonymous Gregorian algorithm. Returns date of Western Easter Sunday."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def nth_weekday(year, month, weekday, n):
    d = date(year, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    d += timedelta(weeks=n - 1)
    return d


def last_weekday(year, month, weekday):
    if month == 12:
        d = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        d = date(year, month + 1, 1) - timedelta(days=1)
    d -= timedelta(days=(d.weekday() - weekday) % 7)
    return d


def observed_fixed(d):
    """Saturday holidays observe Friday; Sunday holidays observe Monday."""
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def us_market_holidays(year):
    """NYSE-style full closes and 1:00 PM ET early closes for one calendar year."""
    rows = []

    def add(d, name, kind, note):
        rows.append({"date": d, "name": name, "kind": kind, "note": note})

    ny = date(year, 1, 1)
    ny_obs = observed_fixed(ny)
    if ny.weekday() == 5:
        add(date(year - 1, 12, 31), "New Year's Day", "closed",
            "US cash market closed (New Year's Day observed).")
    else:
        add(ny_obs, "New Year's Day", "closed", "US cash market closed for New Year's Day.")

    add(nth_weekday(year, 1, 0, 3), "MLK Day", "closed",
        "US cash market closed for Martin Luther King Jr. Day.")
    add(nth_weekday(year, 2, 0, 3), "Presidents' Day", "closed",
        "US cash market closed for Presidents' Day.")
    add(easter_date(year) - timedelta(days=2), "Good Friday", "closed",
        "US cash market closed for Good Friday.")
    add(last_weekday(year, 5, 0), "Memorial Day", "closed",
        "US cash market closed for Memorial Day.")

    june = observed_fixed(date(year, 6, 19))
    add(june, "Juneteenth", "closed", "US cash market closed for Juneteenth.")

    july4 = date(year, 7, 4)
    july_obs = observed_fixed(july4)
    add(july_obs, "Independence Day", "closed", "US cash market closed for Independence Day.")
    july3 = date(year, 7, 3)
    if july3.weekday() < 5 and july3 != july_obs:
        add(july3, "Independence Day eve", "early_close",
            "US cash market closes early at 1:00 PM ET.")

    add(nth_weekday(year, 9, 0, 1), "Labor Day", "closed",
        "US cash market closed for Labor Day.")
    thanksgiving = nth_weekday(year, 11, 3, 4)
    add(thanksgiving, "Thanksgiving", "closed", "US cash market closed for Thanksgiving.")
    add(thanksgiving + timedelta(days=1), "Black Friday", "early_close",
        "US cash market closes early at 1:00 PM ET (Black Friday).")

    christmas = date(year, 12, 25)
    xmas_obs = observed_fixed(christmas)
    add(xmas_obs, "Christmas Day", "closed", "US cash market closed for Christmas Day.")
    eve = date(year, 12, 24)
    if christmas.weekday() == 5:
        # Christmas Saturday: Friday is the observed holiday; Thursday is the early close.
        add(date(year, 12, 23), "Christmas Eve", "early_close",
            "US cash market closes early at 1:00 PM ET (Christmas Eve).")
    elif eve.weekday() < 5 and eve != xmas_obs:
        add(eve, "Christmas Eve", "early_close",
            "US cash market closes early at 1:00 PM ET (Christmas Eve).")
    return rows


def holiday_notices(now, days_back=1, days_ahead=10):
    """Upcoming and just-passed US market holiday / early-close notices."""
    now = now.astimezone(ET) if now.tzinfo else now.replace(tzinfo=ET)
    start = (now - timedelta(days=days_back)).date()
    end = (now + timedelta(days=days_ahead)).date()
    years = {start.year, end.year, now.year}
    seen, out = set(), []
    for year in sorted(years):
        for h in us_market_holidays(year):
            key = (h["date"].isoformat(), h["name"], h["kind"])
            if key in seen:
                continue
            if start <= h["date"] <= end:
                seen.add(key)
                out.append({
                    "iso": h["date"].isoformat(),
                    "day": h["date"].strftime("%a %b %-d"),
                    "name": h["name"],
                    "kind": h["kind"],
                    "note": h["note"],
                    "time": "1:00 PM" if h["kind"] == "early_close" else "Closed",
                })
    out.sort(key=lambda x: x["iso"])
    return out


def mark_combined_releases(rows):
    """When several reports print in the same minute, the 5-min MNQ move is shared."""
    counts = {}
    for r in rows:
        key = (r.get("iso") or "")[:16]
        counts[key] = counts.get(key, 0) + 1
    for r in rows:
        key = (r.get("iso") or "")[:16]
        n = counts.get(key, 1)
        r["same_minute_count"] = n
        if n > 1:
            r["combined_release"] = True
            r["combined_note"] = (
                f"The 5-min move is the combined {r.get('time', '')} release move, "
                "not this report alone."
            )
        else:
            r["combined_release"] = False
            r["combined_note"] = ""
    return rows


def get(url, hdr=None):
    h = {"User-Agent": "Mozilla/5.0"}
    h.update(hdr or {})
    return json.load(urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=25))


def fmt(v, unit, scale):
    if v is None or v == "":
        return ""
    if isinstance(v, str):
        return v
    s = f"{v:g}"
    return s + (unit if unit in ("%",) else "") + (scale if scale else "")


def fetch_tv(now):
    a = (now - timedelta(days=8)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    b = (now + timedelta(days=8)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    j = get(f"https://economic-calendar.tradingview.com/events?from={a}&to={b}&countries=US",
            {"Origin": "https://www.tradingview.com", "Referer": "https://www.tradingview.com/"})
    out = []
    for e in j.get("result", []):
        t = e.get("title", "")
        imp = e.get("importance", -1)
        tl = t.lower()
        if any(k in tl for k in SKIP) or not (imp >= 1 or (imp == 0 and any(k in tl for k in KEEP))):
            continue
        dt = datetime.fromisoformat(e["date"].replace("Z", "+00:00")).astimezone(ET)
        out.append({"dt": dt, "title": t, "impact": "High" if imp >= 1 else "Medium",
                    "actual": e.get("actual"), "forecast": e.get("forecast"), "previous": e.get("previous"),
                    "unit": e.get("unit") or "", "scale": e.get("scale") or ""})
    return out


FF_FEEDS = (
    "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
    "https://nfs.faireconomy.media/ff_calendar_nextweek.json",
)
FF_CACHE = os.path.join(D, "ff_calendar_cache.json")
FF_CACHE_MIN = 45
_FF_MEM = None
TITLE_STOP = {
    "the", "a", "an", "of", "and", "to", "for", "in", "on", "us", "u", "s",
    "mom", "yoy", "qoq", "mm", "m", "index", "rate",
}


def _ff_row(e):
    return {
        "dt": datetime.fromisoformat(e["date"]).astimezone(ET),
        "title": e["title"],
        "impact": e["impact"],
        "actual": None,
        "forecast": e.get("forecast") or None,
        "previous": e.get("previous") or None,
        "unit": "",
        "scale": "",
    }


def _cache_age_min(cache, now):
    stamp = (cache or {}).get("fetched_at")
    if not stamp:
        return None
    try:
        fetched = datetime.fromisoformat(stamp)
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=ET)
        return (now - fetched.astimezone(ET)).total_seconds() / 60.0
    except Exception:
        return None


def load_ff_cache():
    global _FF_MEM
    if _FF_MEM is not None:
        return _FF_MEM
    try:
        with open(FF_CACHE) as f:
            _FF_MEM = json.load(f)
        return _FF_MEM
    except Exception:
        return None


def save_ff_cache(payload):
    global _FF_MEM
    _FF_MEM = payload
    os.makedirs(os.path.dirname(FF_CACHE) or ".", exist_ok=True)
    with open(FF_CACHE, "w") as f:
        json.dump(payload, f, indent=1)
    return payload


def fetch_ff_bundle(now, force=False):
    """Fetch FF thisweek/nextweek at most every FF_CACHE_MIN minutes. Reuse cache on 429/errors."""
    now = now.astimezone(ET) if getattr(now, "tzinfo", None) else now.replace(tzinfo=ET)
    cache = load_ff_cache()
    age = _cache_age_min(cache, now)
    if not force and cache and cache.get("thisweek") is not None and age is not None and age < FF_CACHE_MIN:
        return cache
    thisweek = nextweek = None
    errors = []
    try:
        thisweek = get(FF_FEEDS[0])
    except Exception as ex:
        errors.append(f"{FF_FEEDS[0]}: {ex}")
    try:
        nextweek = get(FF_FEEDS[1])
    except Exception as ex:
        errors.append(f"{FF_FEEDS[1]}: {ex}")
        nextweek = (cache or {}).get("nextweek")
    if thisweek is None:
        if cache and cache.get("thisweek") is not None:
            print("FF thisweek fetch failed; using cached calendar:", "; ".join(errors))
            return cache
        raise RuntimeError("; ".join(errors) or "Forex Factory feeds unavailable")
    return save_ff_cache({
        "fetched_at": now.isoformat(),
        "thisweek": thisweek,
        "nextweek": nextweek,
    })


def ff_thisweek_raw(now=None):
    now = now or datetime.now(ET)
    return fetch_ff_bundle(now).get("thisweek") or []


def _rows_from_raw(raw_lists, impacts):
    out = []
    for rows in raw_lists:
        for e in rows or []:
            if e.get("country") != "USD" or e.get("impact") not in impacts:
                continue
            out.append(_ff_row(e))
    return out


def fetch_ff(now, impacts=("High", "Medium"), urls=None):
    """USD Forex Factory events. thisweek is required; nextweek is used when the feed exists."""
    if urls is None:
        bundle = fetch_ff_bundle(now)
        return _rows_from_raw([bundle.get("thisweek"), bundle.get("nextweek")], impacts)
    out, errors, fetched = [], [], 0
    for i, url in enumerate(urls):
        try:
            rows = get(url)
        except Exception as ex:
            errors.append(f"{url}: {ex}")
            if i == 0:
                raise
            continue
        fetched += 1
        out.extend(_rows_from_raw([rows], impacts))
    if not fetched:
        raise RuntimeError("; ".join(errors) or "Forex Factory feeds unavailable")
    return out


def fetch_ff_high(now):
    return fetch_ff(now, impacts=("High",))


def norm_title(title):
    t = (title or "").lower().replace("non-farm", "nonfarm").replace("non farm", "nonfarm")
    t = t.replace("m/m", " ").replace("y/y", " ").replace("q/q", " ")
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def title_tokens(title):
    return {w for w in norm_title(title).split() if w not in TITLE_STOP and len(w) > 1}


def similar_title(a, b):
    na, nb = norm_title(a), norm_title(b)
    if not na or not nb:
        return False
    if na == nb or na in nb or nb in na:
        return True
    ta, tb = title_tokens(a), title_tokens(b)
    if not ta or not tb:
        return False
    if len(ta & tb) / len(ta | tb) >= 0.5:
        return True
    if "claims" in ta and "claims" in tb:
        return True
    if "fomc" in ta and "fomc" in tb:
        return True
    if "minutes" in ta and "minutes" in tb and ("fomc" in ta or "fomc" in tb):
        return True
    pay_a = bool(ta & {"payroll", "payrolls", "nonfarm", "nfp"})
    pay_b = bool(tb & {"payroll", "payrolls", "nonfarm", "nfp"})
    return pay_a and pay_b


def same_slot(a, b, minutes=5):
    return abs((a - b).total_seconds()) <= minutes * 60


def merge_events(primary, extra):
    """Keep primary (TradingView) rows; add extra events that are not the same time + similar title.
    If a match exists and the extra row is High impact, upgrade the kept row to High."""
    out = [dict(e) for e in primary]
    for e in extra:
        match = next((p for p in out if same_slot(e["dt"], p["dt"]) and similar_title(e["title"], p["title"])), None)
        if match:
            if e.get("impact") == "High":
                match["impact"] = "High"
            if not match.get("forecast") and e.get("forecast"):
                match["forecast"] = e.get("forecast")
            if not match.get("previous") and e.get("previous"):
                match["previous"] = e.get("previous")
            continue
        out.append(dict(e))
    return out


def in_session_window(dt):
    return 7 <= dt.hour < 19


def calendar_covers(events, needed):
    """Return High-impact events from `needed` that are missing from calendar rows."""
    missing = []
    for e in needed:
        dt = e["dt"] if isinstance(e.get("dt"), datetime) else datetime.fromisoformat(e["iso"])
        title = e.get("title", "")
        found = False
        for row in events:
            row_dt = row["dt"] if isinstance(row.get("dt"), datetime) else datetime.fromisoformat(row["iso"])
            if same_slot(dt, row_dt) and similar_title(title, row.get("title", "")):
                found = True
                break
        if not found:
            missing.append(e)
    return missing


def num(x):
    try:
        return float(str(x).replace("%", "").replace("K", "").replace("M", "").replace("B", "").replace(",", ""))
    except Exception:
        return None


def verdict(title, actual, forecast):
    a, f = num(actual), num(forecast)
    if a is None or f is None or a == f:
        return "inline" if a is not None and f is not None else ""
    lower = any(k in title.lower() for k in LOWER_BETTER)
    better = (a < f) if lower else (a > f)
    return "better" if better else "worse"


def reactions(events, now):
    """Save MNQ points moved in the first 5 minutes after each released report (needs 1-min bars, last 7 days)."""
    path = os.path.join(D, "reactions.json")
    hist = json.load(open(path)) if os.path.exists(path) else {}
    try:
        import mnq_feed
        df, _src = mnq_feed.load_bars()
        if df is None or len(df) == 0:
            raise RuntimeError("no MNQ/NQ 1-minute bars")
        df.index = df.index.tz_convert(ET)
        c = df["Close"]
        for e in events:
            if e["dt"] > now - timedelta(minutes=7) or e["dt"] < now - timedelta(days=6):
                continue
            key = e["dt"].strftime("%Y-%m-%d")
            lst = hist.setdefault(e["title"], [])
            if any(x["date"] == key for x in lst):
                continue
            before = c[c.index < e["dt"]]
            after = c[c.index <= e["dt"] + timedelta(minutes=5)]
            if len(before) and len(after) and (e["dt"] - before.index[-1]) < timedelta(minutes=5) and after.index[-1] > e["dt"]:
                lst.append({"date": key, "pts": round(float(after.iloc[-1] - before.iloc[-1]), 1)})
    except Exception as ex:
        print("reactions skipped:", ex)
    for k in hist:
        hist[k] = sorted(hist[k], key=lambda x: x["date"])[-12:]
    json.dump(hist, open(path, "w"), indent=1)
    return hist


def _keep_previous_calendar(now, reason):
    path = os.path.join(D, "calendar.json")
    print("calendar feeds failed:", reason)
    if os.path.exists(path):
        print("keeping previous calendar.json")
        try:
            return json.load(open(path)).get("events", [])
        except Exception:
            pass
    json.dump({"updated_et": now.strftime("%Y-%m-%d %H:%M"), "source": "unavailable", "events": [],
               "holidays": holiday_notices(now)},
              open(path, "w"), indent=1)
    return []


def run():
    now = datetime.now(ET)
    tv, ff_high, ff_all = None, None, None
    tv_err = ff_err = None
    try:
        tv = fetch_tv(now)
    except Exception as ex:
        tv_err = ex
        print("TV failed:", ex)
    try:
        ff_high = fetch_ff_high(now)
    except Exception as ex:
        ff_err = ex
        print("FF high failed:", ex)
    if tv is None and ff_high is None:
        try:
            ff_all = fetch_ff(now)
        except Exception as ex:
            return _keep_previous_calendar(now, f"TV: {tv_err}; FF: {ff_err or ex}")
    if tv is not None and ff_high is not None:
        ev = merge_events(tv, ff_high)
        src = "TradingView + Forex Factory"
    elif tv is not None:
        ev = tv
        src = "TradingView calendar feed"
    elif ff_high is not None:
        try:
            ev = fetch_ff(now)
        except Exception:
            ev = ff_high
        src = "Forex Factory feed (no actual numbers)"
    else:
        ev = ff_all
        src = "Forex Factory feed (no actual numbers)"
    ev.sort(key=lambda e: e["dt"])
    hist = reactions(ev, now)
    rows = []
    for e in ev:
        if not in_session_window(e["dt"]):   # only reports that matter for the US session
            continue
        h = hist.get(e["title"], [])[-4:]
        rows.append({"iso": e["dt"].isoformat(), "day": e["dt"].strftime("%a %b %-d"), "time": e["dt"].strftime("%-I:%M %p"),
                     "title": e["title"], "impact": e["impact"], "why": why(e["title"]),
                     "actual": fmt(e["actual"], e["unit"], e["scale"]), "forecast": fmt(e["forecast"], e["unit"], e["scale"]),
                     "previous": fmt(e["previous"], e["unit"], e["scale"]),
                     "result": verdict(e["title"], e["actual"], e["forecast"]) if e["actual"] is not None else "",
                     "last": [x["pts"] for x in h], "last_n": len(h)})
    mark_combined_releases(rows)
    json.dump({"updated_et": now.strftime("%Y-%m-%d %H:%M"), "source": src, "events": rows,
               "holidays": holiday_notices(now)},
              open(os.path.join(D, "calendar.json"), "w"), indent=1)
    return rows


if __name__ == "__main__":
    r = run()
    print(len(r), "events;", sum(1 for x in r if x["actual"]), "with actuals")
