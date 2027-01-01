"""Free MNQ/NQ prices when Yahoo futures quotes or 1-minute bars go stale.

Yahoo MNQ=F is preferred when its last bar is fresh. If Yahoo is empty or
stuck, fall back to the public CNBC Nasdaq-100 futures feed (@ND.1 / NQ).
MNQ and NQ print the same index points. No API key.
"""
import json
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"
CNBC_QUOTE = (
    "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol"
    "?symbols=%40ND.1&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json&events=1"
)
CNBC_BARS = "https://ts-api.cnbc.com/harmony/app/charts/1D.json?symbol=%40ND.1"
BAR_STALE_MIN = 20
PRICE_STALE_MIN = 25
REOPEN_GRACE_MIN = 30
# CME sometimes closes equity futures on Good Friday and sometimes only early-closes.
GOOD_FRIDAY_FULL_CLOSE_YEARS = {2027}


def now_et(now=None):
    if now is None:
        return datetime.now(ET)
    if now.tzinfo is None:
        return now.replace(tzinfo=ET)
    return now.astimezone(ET)


def finite_price(value):
    if value is None:
        return None
    if isinstance(value, str):
        value = value.replace(",", "").replace("%", "").strip()
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if v != v or v <= 0:
        return None
    return v


def parse_cnbc_time(value):
    if not value:
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    if len(text) >= 5 and (text[-5] in "+-") and text[-3] != ":":
        text = text[:-2] + ":" + text[-2:]
    # Date-only stamps parse as midnight and are not a real Globex trade time.
    if len(text) <= 10:
        return None
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ET)
    dt = dt.astimezone(ET)
    if dt.hour == 0 and dt.minute == 0 and dt.second == 0 and dt.microsecond == 0:
        return None
    return dt


def _nth_weekday(year, month, weekday, n):
    d = datetime(year, month, 1, tzinfo=ET).date()
    d += timedelta(days=(weekday - d.weekday()) % 7)
    d += timedelta(weeks=n - 1)
    return d


def _last_weekday(year, month, weekday):
    if month == 12:
        d = datetime(year + 1, 1, 1, tzinfo=ET).date() - timedelta(days=1)
    else:
        d = datetime(year, month + 1, 1, tzinfo=ET).date() - timedelta(days=1)
    d -= timedelta(days=(d.weekday() - weekday) % 7)
    return d


def _observed_fixed(d):
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def _easter_date(year):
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
    return datetime(year, month, day, tzinfo=ET).date()


def cme_full_close(day):
    """True when CME equity-index futures are closed for the whole calendar day."""
    if day.weekday() >= 5:
        return False
    for year in (day.year - 1, day.year, day.year + 1):
        new_year = datetime(year, 1, 1, tzinfo=ET).date()
        christmas = datetime(year, 12, 25, tzinfo=ET).date()
        if day == new_year or day == _observed_fixed(new_year):
            return True
        if day == christmas or day == _observed_fixed(christmas):
            return True
    good_friday = _easter_date(day.year) - timedelta(days=2)
    if day == good_friday and day.year in GOOD_FRIDAY_FULL_CLOSE_YEARS:
        return True
    return False


def cme_early_close_minute(day):
    """ET minute-of-day when CME equity futures halt or close early, else None."""
    if cme_full_close(day) or day.weekday() >= 5:
        return None
    good_friday = _easter_date(day.year) - timedelta(days=2)
    if day == good_friday:
        return 9 * 60 + 15
    holidays_1300 = {
        _nth_weekday(day.year, 1, 0, 3),   # MLK
        _nth_weekday(day.year, 2, 0, 3),   # Presidents
        _last_weekday(day.year, 5, 0),     # Memorial
        _observed_fixed(day.replace(month=6, day=19)),  # Juneteenth
        _observed_fixed(day.replace(month=7, day=4)),   # Independence Day
        _nth_weekday(day.year, 9, 0, 1),   # Labor Day
        _nth_weekday(day.year, 11, 3, 4),  # Thanksgiving
    }
    if day in holidays_1300:
        return 13 * 60
    thanksgiving = _nth_weekday(day.year, 11, 3, 4)
    if day == thanksgiving + timedelta(days=1):
        return 13 * 60 + 15
    christmas = day.replace(month=12, day=25)
    eve = day.replace(month=12, day=24)
    if day == eve and not cme_full_close(eve):
        return 13 * 60 + 15
    if christmas.weekday() == 5 and day == christmas - timedelta(days=2):
        return 13 * 60 + 15
    return None


def cme_evening_reopens(day):
    """True when Globex equity futures reopen at 18:00 ET on this calendar day."""
    wd = day.weekday()
    if wd == 5:
        return False
    if wd == 6:
        return True
    if wd == 4:
        return False
    early = cme_early_close_minute(day)
    if early is not None and day.weekday() == 4:
        return False
    # Christmas Eve / day-before-holiday early closes do not reopen that evening.
    if early is not None and early != 13 * 60:
        return False
    nxt = day + timedelta(days=1)
    if cme_full_close(nxt):
        return False
    return True


def futures_open(now=None):
    """CME equity-index futures hours in America/New_York, including holidays.

    Regular hours are Sunday 18:00 ET through Friday 17:00 ET, with a daily
    halt from 17:00 to 18:00 ET. Holiday early closes and full closes are
    included so a 16:59 last bar is not treated as stale while Globex is shut.
    """
    now = now_et(now)
    day = now.date()
    wd = now.weekday()
    minutes = now.hour * 60 + now.minute
    if wd == 5:
        return False
    if minutes >= 18 * 60:
        return cme_evening_reopens(day)
    if wd == 6:
        return False
    if cme_full_close(day):
        return False
    early = cme_early_close_minute(day)
    day_close = early if early is not None else 17 * 60
    return minutes < day_close


def last_globex_reopen(now=None):
    """Most recent 18:00 ET session reopen at or before now, if the market opened then."""
    now = now_et(now)
    for i in range(0, 6):
        day = now.date() - timedelta(days=i)
        reopen = datetime(day.year, day.month, day.day, 18, 0, tzinfo=ET)
        if reopen <= now and futures_open(reopen):
            return reopen
    return None


def freshness_required(now=None, grace_min=REOPEN_GRACE_MIN):
    """True when live MNQ bars/prices should be fresh.

    Skip checks while Globex is closed and for a short grace window after the
    18:00 ET reopen, when the newest bar is still the 16:59 halt print.
    """
    now = now_et(now)
    if not futures_open(now):
        return False
    reopen = last_globex_reopen(now)
    if reopen is not None:
        age = (now - reopen).total_seconds() / 60.0
        if 0 <= age < grace_min:
            return False
    return True


def date_only_midnight(stamp):
    """True when a stored ET stamp is a date-only midnight, not an intraday print."""
    if stamp is None:
        return False
    if isinstance(stamp, datetime):
        dt = stamp.astimezone(ET) if stamp.tzinfo else stamp.replace(tzinfo=ET)
        return dt.hour == 0 and dt.minute == 0 and dt.second == 0
    text = str(stamp).strip().replace("T", " ")
    if len(text) <= 10:
        return True
    return text[11:16] == "00:00"


def age_minutes(ts, now=None):
    now = now_et(now)
    if ts is None:
        return None
    if isinstance(ts, (int, float)):
        ts = datetime.fromtimestamp(float(ts), ET)
    elif isinstance(ts, str):
        parsed = parse_cnbc_time(ts)
        if parsed is None:
            try:
                parsed = datetime.strptime(ts[:16], "%Y-%m-%d %H:%M").replace(tzinfo=ET)
            except ValueError:
                return None
        ts = parsed
    if getattr(ts, "tzinfo", None) is None:
        ts = ts.replace(tzinfo=ET)
    return (now - ts.astimezone(ET)).total_seconds() / 60.0


def get_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_cnbc_quote(payload):
    try:
        rows = payload["FormattedQuoteResult"]["FormattedQuote"]
        q = rows[0] if rows else None
    except Exception:
        return None
    if not q or str(q.get("code")) not in ("0", "0.0"):
        if not q or q.get("last") in (None, "", "0"):
            return None
    price = finite_price(q.get("last"))
    if price is None:
        return None
    ts = parse_cnbc_time(q.get("last_time"))
    timedate = str(q.get("last_timedate") or "")
    if "12:00 AM" in timedate or timedate.startswith("00:00"):
        ts = None
    prev = finite_price(q.get("previous_day_closing"))
    change = None
    raw_chg = q.get("change")
    if raw_chg not in (None, ""):
        try:
            change = float(str(raw_chg).replace(",", "").replace("+", ""))
        except ValueError:
            change = None
    change_pct = None
    raw_pct = q.get("change_pct")
    if raw_pct not in (None, ""):
        try:
            change_pct = float(str(raw_pct).replace(",", "").replace("%", "").replace("+", ""))
        except ValueError:
            change_pct = None
    return {
        "price": price,
        "prev": prev,
        "change": change,
        "change_pct": change_pct,
        "ts": ts,
        "source": "cnbc",
        "delayed": True,
        "symbol": q.get("altSymbol") or q.get("symbol") or "@ND.1",
    }


def fetch_cnbc_quote(getter=None):
    getter = getter or get_json
    try:
        return parse_cnbc_quote(getter(CNBC_QUOTE))
    except Exception as ex:
        print("CNBC quote failed:", ex)
        return None


def parse_cnbc_bars(payload):
    try:
        bars = payload["barData"]["priceBars"]
    except Exception:
        return []
    out = []
    for bar in bars or []:
        px_o = finite_price(bar.get("open"))
        px_h = finite_price(bar.get("high"))
        px_l = finite_price(bar.get("low"))
        px_c = finite_price(bar.get("close"))
        ms = bar.get("tradeTimeinMills")
        if None in (px_o, px_h, px_l, px_c) or ms is None:
            continue
        try:
            ts = datetime.fromtimestamp(int(ms) / 1000.0, ET)
        except Exception:
            continue
        out.append({"ts": ts, "Open": px_o, "High": px_h, "Low": px_l, "Close": px_c})
    out.sort(key=lambda r: r["ts"])
    return out


def bars_frame(rows):
    if not rows:
        return None
    import pandas as pd
    idx = pd.DatetimeIndex([r["ts"] for r in rows], tz=ET)
    return pd.DataFrame(
        {
            "Open": [r["Open"] for r in rows],
            "High": [r["High"] for r in rows],
            "Low": [r["Low"] for r in rows],
            "Close": [r["Close"] for r in rows],
        },
        index=idx,
    )


def fetch_cnbc_bars(getter=None):
    getter = getter or get_json
    try:
        return bars_frame(parse_cnbc_bars(getter(CNBC_BARS)))
    except Exception as ex:
        print("CNBC bars failed:", ex)
        return None


def yahoo_bars(ticker=None):
    try:
        import yfinance as yf
        t = ticker or yf.Ticker("MNQ=F")
        df = t.history(period="5d", interval="1m")
        if df is None or len(df) == 0 or "Close" not in df:
            return None
        idx = df.index
        if getattr(idx, "tz", None) is None:
            df = df.copy()
            df.index = idx.tz_localize("UTC").tz_convert(ET)
        else:
            df = df.copy()
            df.index = idx.tz_convert(ET)
        return df
    except Exception as ex:
        print("Yahoo MNQ bars failed:", ex)
        return None


def last_bar_time(df):
    if df is None:
        return None
    try:
        if len(df) == 0:
            return None
        ts = df.index[-1]
        if getattr(ts, "to_pydatetime", None):
            ts = ts.to_pydatetime()
        if getattr(ts, "tzinfo", None) is None:
            ts = ts.replace(tzinfo=ET)
        return ts.astimezone(ET)
    except Exception:
        return None


def _as_et(ts):
    if ts is None:
        return None
    if getattr(ts, "to_pydatetime", None):
        ts = ts.to_pydatetime()
    if isinstance(ts, (int, float)):
        ts = datetime.fromtimestamp(float(ts), ET)
    if isinstance(ts, str):
        ts = parse_cnbc_time(ts)
        if ts is None:
            return None
    if getattr(ts, "tzinfo", None) is None:
        ts = ts.replace(tzinfo=ET)
    return ts.astimezone(ET)


def bar_in_session(ts):
    """True when a 1-minute bar stamp falls inside CME equity-index Globex hours."""
    ts = _as_et(ts)
    if ts is None:
        return False
    return futures_open(ts)


def session_bars(df):
    """Drop halt, weekend, holiday, and other closed-market prints.

    CNBC can emit flat bars after the 17:00 ET close, including a 17:40 halt
    print and an 18:01 stamp on a holiday evening when Globex does not reopen.
    Those bars must not advance the session clock.
    """
    if df is None:
        return None
    try:
        if len(df) == 0:
            return df
    except Exception:
        return df
    keep = [bar_in_session(ts) for ts in df.index]
    if all(keep):
        return df
    return df.loc[keep]


def last_session_bar_time(df):
    return last_bar_time(session_bars(df))


def quote_in_session(quote):
    """False when a quote timestamp is a closed-market or halt stamp."""
    if not quote or quote.get("price") is None:
        return False
    ts = quote.get("ts")
    if ts is None:
        return True
    ts = _as_et(ts)
    if ts is None:
        return True
    return futures_open(ts)


def bars_fresh(df, now=None, max_age_min=BAR_STALE_MIN):
    ts = last_session_bar_time(df) or last_bar_time(df)
    if ts is None:
        return False
    now = now_et(now)
    if not freshness_required(now):
        return True
    age = age_minutes(ts, now)
    return age is not None and age <= max_age_min


def load_bars(now=None, yahoo_ticker=None, getter=None):
    """Return (df, source). Prefer fresh Yahoo MNQ 1-minute bars, else CNBC NQ 1-minute bars."""
    now = now_et(now)
    ydf = yahoo_bars(yahoo_ticker)
    cdf = None

    def _cnbc():
        nonlocal cdf
        if cdf is None:
            cdf = fetch_cnbc_bars(getter)
        return cdf

    y_sess = last_session_bar_time(ydf)
    if ydf is not None and bars_fresh(ydf, now):
        c_sess = last_session_bar_time(_cnbc())
        if c_sess is not None and (y_sess is None or c_sess > y_sess):
            return cdf, "cnbc"
        return ydf, "yahoo"
    if ydf is not None and not futures_open(now) and len(ydf):
        c_sess = last_session_bar_time(_cnbc())
        if c_sess is not None and (y_sess is None or c_sess > y_sess):
            return cdf, "cnbc"
        return ydf, "yahoo"
    cdf = _cnbc()
    if cdf is not None and len(cdf):
        return cdf, "cnbc"
    if ydf is not None and len(ydf):
        return ydf, "yahoo-stale"
    return None, "unavailable"


def quote_fresh(quote, now=None, max_age_min=PRICE_STALE_MIN):
    if not quote or quote.get("price") is None:
        return False
    now = now_et(now)
    if not freshness_required(now):
        return True
    age = age_minutes(quote.get("ts"), now)
    return age is not None and age <= max_age_min


def best_quote(now=None, yahoo_quote=None, getter=None):
    """Pick the freshest usable last price. CNBC is used when Yahoo is missing or older."""
    now = now_et(now)
    cnbc = fetch_cnbc_quote(getter)
    candidates = []
    if yahoo_quote and finite_price(yahoo_quote.get("price")) is not None:
        candidates.append(yahoo_quote)
    if cnbc:
        candidates.append(cnbc)
    if not candidates:
        return None
    def key(q):
        ts = q.get("ts")
        if ts is None:
            return 0.0
        if isinstance(ts, datetime):
            return ts.timestamp()
        try:
            return float(ts)
        except (TypeError, ValueError):
            return 0.0
    candidates.sort(key=key, reverse=True)
    fresh = [q for q in candidates if quote_fresh(q, now)]
    return (fresh or candidates)[0]


def stamp_et(ts):
    if ts is None:
        return None
    if isinstance(ts, (int, float)):
        ts = datetime.fromtimestamp(float(ts), ET)
    if isinstance(ts, str):
        ts = parse_cnbc_time(ts) or ts
    if isinstance(ts, datetime):
        return ts.astimezone(ET).strftime("%Y-%m-%d %H:%M")
    return None
