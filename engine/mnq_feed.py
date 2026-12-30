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
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ET)
    return dt.astimezone(ET)


def futures_open(now=None):
    """CME equity-index futures: Sun 6:00 PM ET to Fri 5:00 PM ET, daily halt 5-6 PM ET."""
    now = now_et(now)
    wd = now.weekday()
    minutes = now.hour * 60 + now.minute
    if wd == 5:
        return False
    if wd == 6:
        return minutes >= 18 * 60
    if wd == 4 and minutes >= 17 * 60:
        return False
    if 17 * 60 <= minutes < 18 * 60:
        return False
    return True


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


def bars_fresh(df, now=None, max_age_min=BAR_STALE_MIN):
    ts = last_bar_time(df)
    if ts is None:
        return False
    now = now_et(now)
    if not futures_open(now):
        return True
    age = age_minutes(ts, now)
    return age is not None and age <= max_age_min


def load_bars(now=None, yahoo_ticker=None, getter=None):
    """Return (df, source). Prefer fresh Yahoo MNQ 1-minute bars, else CNBC NQ 1-minute bars."""
    now = now_et(now)
    ydf = yahoo_bars(yahoo_ticker)
    if ydf is not None and bars_fresh(ydf, now):
        return ydf, "yahoo"
    if ydf is not None and not futures_open(now) and len(ydf):
        return ydf, "yahoo"
    cdf = fetch_cnbc_bars(getter)
    if cdf is not None and len(cdf):
        return cdf, "cnbc"
    if ydf is not None and len(ydf):
        return ydf, "yahoo-stale"
    return None, "unavailable"


def quote_fresh(quote, now=None, max_age_min=PRICE_STALE_MIN):
    if not quote or quote.get("price") is None:
        return False
    now = now_et(now)
    if not futures_open(now):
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
