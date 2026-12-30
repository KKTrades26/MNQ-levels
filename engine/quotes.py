"""Reliable last price, previous close, and session % change from Yahoo.

Yahoo sometimes skips a daily bar or writes NaN. Comparing the last two
daily rows then measures a two-day move and labels it as today. These
helpers drop bad rows, prefer quote previous-close fields, and rebuild a
missing prior session from intraday bars when needed.
"""
import math
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")


def now_et(now=None):
    if now is None:
        return datetime.now(ET)
    if now.tzinfo is None:
        return now.replace(tzinfo=ET)
    return now.astimezone(ET)


def finite_price(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v) or v <= 0:
        return None
    return v


def bar_date(ts):
    if ts is None:
        return None
    try:
        if getattr(ts, "tzinfo", None) is not None or getattr(ts, "tz", None) is not None:
            try:
                ts = ts.tz_convert(ET) if hasattr(ts, "tz_convert") else ts.astimezone(ET)
            except Exception:
                try:
                    ts = ts.astimezone(ET)
                except Exception:
                    pass
        if hasattr(ts, "date"):
            d = ts.date()
            return d() if callable(d) else d
    except Exception:
        return None
    return None


def prior_weekday(day):
    d = day - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def lookup_price(obj, keys):
    if obj is None:
        return None
    for key in keys:
        raw = None
        try:
            if isinstance(obj, dict):
                raw = obj.get(key)
            else:
                try:
                    raw = obj[key]
                except Exception:
                    raw = getattr(obj, key, None)
        except Exception:
            raw = getattr(obj, key, None)
        px = finite_price(raw)
        if px is not None:
            return px
    return None


def history(ticker, period, interval=None):
    try:
        if interval:
            return ticker.history(period=period, interval=interval)
        return ticker.history(period=period)
    except TypeError:
        try:
            return ticker.history(period=period)
        except Exception:
            return None
    except Exception:
        return None


def clean_close_rows(df):
    """Return [(date, close), ...] with NaN / non-positive rows dropped."""
    if df is None:
        return []
    try:
        if len(df) == 0 or "Close" not in df:
            return []
    except Exception:
        return []
    rows = []
    for ts, raw in zip(df.index, df["Close"].tolist()):
        px = finite_price(raw)
        day = bar_date(ts)
        if px is None or day is None:
            continue
        rows.append((day, px, ts))
    return rows


def last_close_on(df, day):
    rows = [r for r in clean_close_rows(df) if r[0] == day]
    return rows[-1][1] if rows else None


def last_valid_close(df):
    rows = clean_close_rows(df)
    if not rows:
        return None, None
    return rows[-1][1], rows[-1][0]


def quote_fields(ticker):
    fast = getattr(ticker, "fast_info", None)
    info = None
    try:
        info = ticker.info
    except Exception:
        info = getattr(ticker, "info", None)
    last = lookup_price(fast, (
        "last_price", "lastPrice", "regular_market_price", "regularMarketPrice",
    )) or lookup_price(info, (
        "regularMarketPrice", "currentPrice", "postMarketPrice", "preMarketPrice",
    ))
    prev = lookup_price(fast, (
        "previous_close", "previousClose", "regular_market_previous_close",
        "regularMarketPreviousClose",
    )) or lookup_price(info, (
        "regularMarketPreviousClose", "previousClose",
    ))
    return last, prev


def _intraday_last(ticker):
    for interval, period, label in (("1m", "1d", "1m bars"), ("5m", "5d", "5m bars")):
        px, day = last_valid_close(history(ticker, period, interval=interval))
        if px is not None:
            return px, day, label
    return None, None, None


def _close_on_day(ticker, day):
    for interval, period in (("1m", "5d"), ("5m", "5d"), ("1d", "10d")):
        px = last_close_on(history(ticker, period, interval=interval), day)
        if px is not None:
            return px
    return None


def session_change(ticker, now=None):
    """Today's price vs the actual prior trading day's close.

    Returns dict: price, prev, chg_pct, price_source, prev_source.
    Missing values are None.
    """
    now = now_et(now)
    today = now.date()
    expected_prev = prior_weekday(today)
    quote_last, quote_prev = quote_fields(ticker)

    daily = history(ticker, "10d")
    daily_rows = clean_close_rows(daily)
    prior_daily = [r for r in daily_rows if r[0] < today]
    today_daily = [r for r in daily_rows if r[0] == today]
    daily_prev = prior_daily[-1][1] if prior_daily else None
    daily_prev_date = prior_daily[-1][0] if prior_daily else None
    skipped = daily_prev_date is None or daily_prev_date < expected_prev

    prev, prev_src = None, None
    reconstructed = _close_on_day(ticker, expected_prev) if skipped or quote_prev is None else None

    if quote_prev is not None:
        quote_matches_stale_daily = (
            skipped and daily_prev is not None
            and abs(quote_prev - daily_prev) / daily_prev < 0.0015
        )
        if quote_matches_stale_daily and reconstructed is not None:
            prev, prev_src = reconstructed, f"intraday close on {expected_prev}"
        else:
            prev, prev_src = quote_prev, "quote previous close"
    if prev is None and reconstructed is not None:
        prev, prev_src = reconstructed, f"intraday close on {expected_prev}"
    if prev is None and daily_prev is not None and not skipped:
        prev, prev_src = daily_prev, f"daily close on {daily_prev_date}"
    if prev is None and daily_prev is not None:
        prev, prev_src = daily_prev, f"daily close on {daily_prev_date} (prior session may be missing)"

    intra_px, intra_day, intra_label = _intraday_last(ticker)
    price, price_src = None, None
    if quote_last is not None:
        price, price_src = quote_last, "quote last"
    elif intra_px is not None:
        price, price_src = intra_px, intra_label
    elif today_daily:
        price, price_src = today_daily[-1][1], "daily close today"
    elif daily_rows:
        price, price_src = daily_rows[-1][1], f"daily close on {daily_rows[-1][0]}"

    # If the cash session is underway, prefer a fresh intraday print over a
    # stale daily close from a previous day.
    if intra_px is not None and intra_day == today:
        if price is None or (today_daily == [] and price_src and price_src.startswith("daily")):
            price, price_src = intra_px, intra_label
        elif quote_last is None:
            price, price_src = intra_px, intra_label

    chg = None
    if price is not None and prev is not None and prev != 0:
        chg = (price / prev - 1.0) * 100.0
    return {
        "price": price,
        "prev": prev,
        "chg_pct": chg,
        "price_source": price_src,
        "prev_source": prev_src,
    }


def live_price(symbol, fallback=None, now=None, ticker=None):
    """Latest usable price for a Yahoo symbol. Returns (price, source)."""
    if ticker is None:
        import yfinance as yf
        ticker = yf.Ticker(symbol)
    snap = session_change(ticker, now=now)
    yahoo_px = snap["price"]
    yahoo_src = snap["price_source"] or symbol
    if symbol in ("MNQ=F", "NQ=F"):
        try:
            import mnq_feed
            yahoo_quote = None
            if yahoo_px is not None:
                yahoo_quote = {"price": yahoo_px, "source": "yahoo", "ts": None}
                bars = mnq_feed.yahoo_bars(ticker)
                ts = mnq_feed.last_bar_time(bars)
                if ts is not None:
                    yahoo_quote["ts"] = ts
            picked = mnq_feed.best_quote(now=now, yahoo_quote=yahoo_quote)
            if picked and picked.get("price") is not None:
                src = picked.get("source") or "quote"
                if src == "yahoo" and yahoo_src:
                    src = yahoo_src
                return picked["price"], src
        except Exception as ex:
            print("MNQ fallback quote skipped:", ex)
    if yahoo_px is not None:
        return yahoo_px, yahoo_src
    if fallback is not None:
        px = finite_price(fallback)
        if px is not None:
            return px, "levels snapshot"
    return None, "unavailable"
