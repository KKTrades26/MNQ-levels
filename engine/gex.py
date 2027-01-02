"""
GEX calculator for MNQ (v2.0: multiple walls, charm, VEX, expected move).
Pulls QQQ options data from Yahoo Finance (free, delayed), computes gamma
levels, and converts them to MNQ prices.

One-time setup (in the black window):   pip install yfinance

Usage:
  python gex.py                 -> downloads data, asks for current MNQ price
  python gex.py --mnq 28120     -> same, without asking
  python gex.py --file test.json --mnq 28120   -> use a saved CBOE-format file (for testing)
"""
import json
import math
import re
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

MAX_DAYS = 45          # only use expirations within this many days
CONTRACT = 100         # shares per option contract
RATE = 0.04            # rough risk-free rate for the gamma formula
N_WALLS = 4            # how many call walls / put walls to show
MIN_GAP = 3.0          # walls must be at least this many QQQ dollars apart
SYMBOL = re.compile(r"^([A-Z]+)(\d{6})([CP])(\d{8})$")

ET = ZoneInfo("America/New_York")
# QQQ / equity index options keep trading until 16:15 ET.
OPTION_CLOSE_HOUR = 16
OPTION_CLOSE_MINUTE = 15
MIN_T_SECONDS = 60     # keep Black-Scholes defined in the last minute
IV_MIN = 0.01          # 1% floor: 0DTE ATM IV is often below the old 5% cut
IV_MAX = 3.0
SECONDS_PER_YEAR = 365.0 * 24.0 * 3600.0
# Yahoo often prints impliedVolatility=0.25 when it has no real quote.
YAHOO_PLACEHOLDER_IV = 0.25
YAHOO_PLACEHOLDER_TOL = 0.0015


class SpotUnavailable(Exception):
    """Yahoo did not return a usable QQQ/NDX spot after every fallback."""


class SnapshotRejected(Exception):
    """Option chain failed sanity checks (flat IV, empty ATM quotes, etc.)."""


def yahoo_blocked(err):
    """True when Yahoo rate-limited, blocked, or refused the options request."""
    text = str(err or "").lower()
    needles = (
        "429",
        "too many",
        "rate limit",
        "ratelimit",
        "blocked",
        "forbidden",
        "unauthorized",
        "invalid crumb",
        "401",
        "403",
    )
    return any(n in text for n in needles)


def load(path):
    with open(path) as f:
        return json.load(f)


def now_et(now=None):
    if now is None:
        return datetime.now(ET)
    if now.tzinfo is None:
        return now.replace(tzinfo=ET)
    return now.astimezone(ET)


def finite_price(value):
    """Return a positive finite float, or None."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v) or v <= 0:
        return None
    return v


def finite_number(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    return v


def expiry_close(exp_date):
    return datetime(
        exp_date.year, exp_date.month, exp_date.day,
        OPTION_CLOSE_HOUR, OPTION_CLOSE_MINUTE, tzinfo=ET,
    )


def contract_clock(exp_date, now=None):
    """Days-to-expiry and year-fraction T using America/New_York.

    Returns None when the contract is already expired (after 16:15 ET on
    expiry day) or outside MAX_DAYS.
    """
    now = now_et(now)
    close = expiry_close(exp_date)
    if now >= close:
        return None
    days = (exp_date - now.date()).days
    if days < 0 or days > MAX_DAYS:
        return None
    seconds = max((close - now).total_seconds(), MIN_T_SECONDS)
    return days, seconds / SECONDS_PER_YEAR


def _bar_date(ts):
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


def clean_close_series(df):
    """Drop NaN / non-finite / non-positive closes. Returns a filtered frame or None."""
    if df is None:
        return None
    try:
        if len(df) == 0 or "Close" not in df:
            return None
    except Exception:
        return None
    out = df.copy()
    closes = []
    keep = []
    for i, raw in enumerate(out["Close"].tolist()):
        px = finite_price(raw)
        keep.append(px is not None)
        closes.append(px if px is not None else float("nan"))
    out = out.loc[keep].copy()
    if len(out) == 0:
        return None
    return out


def last_valid_close(df):
    cleaned = clean_close_series(df)
    if cleaned is None:
        return None, None
    px = finite_price(cleaned["Close"].iloc[-1])
    day = _bar_date(cleaned.index[-1])
    return px, day


def _history(ticker, period, interval=None):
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


def _lookup_price(obj, keys):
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


def _quote_fallbacks(ticker):
    """fast_info / info / option-chain underlyingPrice."""
    sources = []
    fast = getattr(ticker, "fast_info", None)
    px = _lookup_price(fast, (
        "last_price", "lastPrice", "regular_market_price", "regularMarketPrice",
        "previous_close", "previousClose",
    ))
    if px is not None:
        sources.append((px, "fast_info"))
        return sources
    info = None
    try:
        info = ticker.info
    except Exception:
        info = getattr(ticker, "info", None)
    px = _lookup_price(info, (
        "regularMarketPrice", "currentPrice", "postMarketPrice",
        "preMarketPrice", "previousClose", "regularMarketPreviousClose",
    ))
    if px is not None:
        sources.append((px, "info"))
        return sources
    # Last resort: some Yahoo option payloads carry underlyingPrice.
    try:
        expiries = list(getattr(ticker, "options", []) or [])
    except Exception:
        expiries = []
    if expiries:
        try:
            chain = ticker.option_chain(expiries[0])
            under = getattr(chain, "underlying", None)
            px = _lookup_price(under, ("regularMarketPrice", "underlyingPrice", "lastPrice"))
            if px is None and isinstance(under, dict):
                px = _lookup_price(under, ("regularMarketPrice", "underlyingPrice"))
            if px is not None:
                sources.append((px, "options underlyingPrice"))
        except Exception:
            pass
    return sources


def expected_session_date(now=None):
    """Cash-session date the spot should belong to."""
    now = now_et(now)
    mins = now.hour * 60 + now.minute
    is_open = now.weekday() < 5 and 9 * 60 + 30 <= mins < 16 * 60
    day = now.date()
    if not is_open and (now.weekday() >= 5 or mins < 9 * 60 + 30):
        day -= timedelta(days=1)
        while day.weekday() >= 5:
            day -= timedelta(days=1)
    return is_open, day


def fetch_spot(ticker, now=None, symbol="QQQ"):
    """Resilient spot: drop NaN daily rows, then fall back to intraday / quotes.

    Yahoo sometimes returns a NaN daily close or skips a session entirely
    (QQQ/^NDX missing 2026-12-22). Never convert NaN to a price.
    """
    now = now_et(now)
    is_open, session_day = expected_session_date(now)

    daily = _history(ticker, "10d")
    daily_px, daily_day = last_valid_close(daily)
    daily_dates = set()
    cleaned_daily = clean_close_series(daily)
    if cleaned_daily is not None:
        daily_dates = {_bar_date(i) for i in cleaned_daily.index}
        daily_dates.discard(None)
    daily_stale = (
        daily_px is None
        or daily_day is None
        or daily_day < session_day
        or session_day not in daily_dates
    )

    # During the cash session, or when the daily bar is missing/NaN, prefer a
    # live/intraday print so a hole in Yahoo's daily history cannot freeze spot.
    prefer_fresh = is_open or daily_stale or daily_px is None

    if prefer_fresh:
        for interval, period, label in (("1m", "1d", "1m bars"), ("5m", "5d", "5m bars")):
            intra = _history(ticker, period, interval=interval)
            px, _day = last_valid_close(intra)
            if px is not None:
                return px, f"{symbol} {label}"
        for px, label in _quote_fallbacks(ticker):
            return px, f"{symbol} {label}"

    if daily_px is not None:
        return daily_px, f"{symbol} last valid daily close"

    for interval, period, label in (("1m", "1d", "1m bars"), ("5m", "5d", "5m bars")):
        intra = _history(ticker, period, interval=interval)
        px, _day = last_valid_close(intra)
        if px is not None:
            return px, f"{symbol} {label}"
    for px, label in _quote_fallbacks(ticker):
        return px, f"{symbol} {label}"

    raise SpotUnavailable(f"no usable {symbol} spot from Yahoo daily, intraday, or quote fallbacks")


def _row_get(row, key, default=None):
    try:
        if hasattr(row, "get"):
            return row.get(key, default)
        return row[key]
    except Exception:
        return default


def _mid_price(row):
    bid = finite_price(_row_get(row, "bid"))
    ask = finite_price(_row_get(row, "ask"))
    last = finite_price(_row_get(row, "lastPrice"))
    if bid is not None and ask is not None:
        return 0.5 * (bid + ask)
    if last is not None:
        return last
    if ask is not None:
        return ask
    if bid is not None:
        return bid
    return None


def _norm_cdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_price(S, K, T, iv, call=True):
    if T <= 0 or iv <= 0 or S <= 0 or K <= 0:
        return max(S - K, 0.0) if call else max(K - S, 0.0)
    sq = iv * math.sqrt(T)
    d1 = (math.log(S / K) + (RATE + 0.5 * iv * iv) * T) / sq
    d2 = d1 - sq
    df = math.exp(-RATE * T)
    if call:
        return S * _norm_cdf(d1) - K * df * _norm_cdf(d2)
    return K * df * _norm_cdf(-d2) - S * _norm_cdf(-d1)


def implied_vol(price, S, K, T, call=True):
    """Black-Scholes implied vol by bisection. Returns None if it cannot invert."""
    px = finite_price(price)
    if px is None or T <= 0 or S <= 0 or K <= 0:
        return None
    intrinsic = max(S - K, 0.0) if call else max(K - S, 0.0)
    if px < intrinsic * 0.5:
        return None
    lo, hi = 1e-4, 5.0
    plo, phi = bs_price(S, K, T, lo, call), bs_price(S, K, T, hi, call)
    if not (plo <= px <= phi or phi <= px <= plo):
        # price outside the bracket: still try, but reject wild results later
        if px > phi:
            return None
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        pm = bs_price(S, K, T, mid, call)
        if pm > px:
            hi = mid
        else:
            lo = mid
    iv = 0.5 * (lo + hi)
    if IV_MIN < iv < IV_MAX:
        return iv
    return None


def is_yahoo_placeholder_iv(raw):
    """True when Yahoo stuffed the default 25% IV instead of a real quote."""
    iv = finite_number(raw)
    if iv is None:
        return False
    # Chains store IV as a fraction (0.25). Surface JSON stores percent (25.0).
    if abs(iv - YAHOO_PLACEHOLDER_IV) <= YAHOO_PLACEHOLDER_TOL:
        return True
    if abs(iv - 25.0) <= 0.05:
        return True
    return False


def _usable_yahoo_iv(raw):
    iv = finite_number(raw)
    if iv is None:
        return None
    # Yahoo placeholder / missing IV is ~0 or a tiny number, not a real quote.
    if iv <= 0.001:
        return None
    # Default 25% is not a quote. Leave it missing so mid / peer / ATM can fill.
    if is_yahoo_placeholder_iv(iv):
        return None
    if IV_MIN < iv < IV_MAX:
        return iv
    # Below the floor but not a placeholder: treat as missing so calls and puts
    # take the same fallback path instead of dropping only the cheap side.
    return None


def _collect_side(df, is_call):
    rows = []
    if df is None:
        return rows
    try:
        iterator = df.iterrows()
    except Exception:
        return rows
    for _, r in iterator:
        strike = finite_price(_row_get(r, "strike"))
        oi = finite_number(_row_get(r, "openInterest")) or 0.0
        if strike is None:
            continue
        rows.append({
            "call": is_call,
            "strike": strike,
            "oi": oi,
            "yahoo_iv": _usable_yahoo_iv(_row_get(r, "impliedVolatility")),
            "raw_iv": finite_number(_row_get(r, "impliedVolatility")),
            "mid": _mid_price(r),
            "bid": finite_number(_row_get(r, "bid")),
            "ask": finite_number(_row_get(r, "ask")),
        })
    return rows


def resolve_chain_iv(calls, puts, spot, T):
    """Fill missing/low IV symmetrically for calls and puts.

    Yahoo 0DTE often prints ~3% call IV and ~5% put IV. The old 5% floor
    dropped only the calls. We keep real low IV, and when IV is missing we
    invert the mid, then use the same-strike peer, then an ATM reference.
    """
    by_strike_call = {r["strike"]: r for r in calls}
    by_strike_put = {r["strike"]: r for r in puts}

    atm_ivs = []
    if calls or puts:
        strikes = [r["strike"] for r in calls + puts]
        if strikes:
            k0 = min(strikes, key=lambda x: abs(x - spot))
            for side in (by_strike_call.get(k0), by_strike_put.get(k0)):
                if side and side["yahoo_iv"] is not None:
                    atm_ivs.append(side["yahoo_iv"])
    atm_ref = sum(atm_ivs) / len(atm_ivs) if atm_ivs else None

    resolved = []
    for row in calls + puts:
        iv = row["yahoo_iv"]
        if iv is None and row["mid"] is not None:
            iv = implied_vol(row["mid"], spot, row["strike"], T, call=row["call"])
        if iv is None:
            peer_map = by_strike_put if row["call"] else by_strike_call
            peer = peer_map.get(row["strike"])
            if peer is not None:
                iv = peer["yahoo_iv"]
                if iv is None and peer["mid"] is not None:
                    iv = implied_vol(peer["mid"], spot, peer["strike"], T, call=peer["call"])
        if iv is None:
            iv = atm_ref
        if iv is None or not (IV_MIN < iv < IV_MAX):
            continue
        if not (row["oi"] > 0):
            continue
        resolved.append({
            "call": row["call"],
            "strike": row["strike"],
            "T": T,
            "iv": iv,
            "oi": row["oi"],
            "bid": row["bid"],
            "ask": row["ask"],
            "mid": row["mid"],
        })
    return resolved, atm_ref


def snapshot_quality(spot, opts):
    """Reject junk Yahoo chains (flat pre-market IV, empty ATM market, etc.)."""
    if not opts:
        return False, "no usable option rows"
    if finite_price(spot) is None:
        return False, "spot is missing or NaN"
    if len(opts) < 40:
        return False, f"too few usable option rows ({len(opts)})"

    ivs = [o["iv"] for o in opts]
    mean = sum(ivs) / len(ivs)
    var = sum((x - mean) ** 2 for x in ivs) / len(ivs)
    std = math.sqrt(var)
    uniq = len({round(iv, 3) for iv in ivs})
    modal = max(({round(iv, 3) for iv in ivs}), key=lambda v: sum(1 for x in ivs if round(x, 3) == v))
    modal_share = sum(1 for x in ivs if round(x, 3) == modal) / len(ivs)

    by_days = {}
    for o in opts:
        by_days.setdefault(o["days"], []).append(o["iv"])
    expiry_means = [sum(v) / len(v) for v in by_days.values()]
    expiry_flat = False
    if len(expiry_means) >= 3:
        emean = sum(expiry_means) / len(expiry_means)
        evar = sum((x - emean) ** 2 for x in expiry_means) / len(expiry_means)
        expiry_flat = math.sqrt(evar) < 0.002 and uniq <= 4

    if (std < 0.004 and uniq <= 3) or modal_share >= 0.85 or expiry_flat:
        return False, (
            f"flat/placeholder IV across strikes/expiries "
            f"(std={std:.4f}, unique={uniq}, modal_share={modal_share:.2f}, mean={mean:.3%})"
        )

    atm = [o for o in opts if abs(o["strike"] - spot) <= max(3.0, 0.01 * spot)]
    if len(atm) < 2:
        return False, "no usable ATM calls and puts near spot"
    atm_sides = {bool(o["call"]) for o in atm}
    if atm_sides != {True, False}:
        return False, "ATM chain is missing one side (calls or puts)"

    quoted = 0
    for o in atm:
        bid, ask, mid = o.get("bid"), o.get("ask"), o.get("mid")
        if (finite_price(bid) is not None or finite_price(ask) is not None
                or finite_price(mid) is not None or o.get("oi", 0) > 0):
            quoted += 1
    if quoted == 0:
        return False, "ATM strikes have no bid/ask/OI"

    net = sum(gex_of(o, spot) for o in opts)
    if abs(net) < 1.0 and std < 0.01:
        return False, f"net GEX is ~0 with degenerate IV (net={net:.4f}, iv_std={std:.4f})"
    return True, "ok"


def load_yahoo(now=None, ticker=None):
    if ticker is None:
        try:
            import yfinance as yf
        except ImportError:
            print("Missing helper. In this black window type:   pip install yfinance")
            print("Then run the script again.")
            sys.exit(1)
        ticker = yf.Ticker("QQQ")
    now = now_et(now)
    spot, spot_src = fetch_spot(ticker, now=now, symbol="QQQ")
    print(f"QQQ spot: {spot:.2f} ({spot_src})")
    out = []
    raw_atm_quotes = []
    try:
        expiries = list(ticker.options or [])
    except Exception as e:
        raise SnapshotRejected(f"could not list QQQ expiries: {e}")
    if not expiries:
        raise SnapshotRejected("Yahoo returned no QQQ expiries")
    wanted = 0
    fetched = 0
    blocked = 0
    for exp in expiries:
        try:
            exp_date = datetime.strptime(exp, "%Y-%m-%d").date()
        except Exception:
            continue
        clock = contract_clock(exp_date, now)
        if clock is None:
            continue
        days, T = clock
        wanted += 1
        try:
            chain = ticker.option_chain(exp)
        except Exception as e:
            if yahoo_blocked(e):
                blocked += 1
                raise SnapshotRejected(f"Yahoo blocked or rate-limited the options chain: {e}")
            continue
        fetched += 1
        calls = _collect_side(getattr(chain, "calls", None), True)
        puts = _collect_side(getattr(chain, "puts", None), False)
        resolved, _atm = resolve_chain_iv(calls, puts, spot, T)
        for row in resolved:
            raw_atm_quotes.append(row)
            out.append({
                "call": row["call"],
                "strike": row["strike"],
                "T": T,
                "days": days,
                "iv": row["iv"],
                "oi": row["oi"],
            })
    if wanted and fetched == 0:
        why = "Yahoo blocked or rate-limited the options chain" if blocked else "Yahoo returned an empty options chain"
        raise SnapshotRejected(why)
    if wanted >= 3 and fetched < max(1, wanted // 2):
        raise SnapshotRejected(
            f"Yahoo returned only {fetched} of {wanted} needed expiries"
        )
    # Quality uses bid/ask when present; gex math only needs the slim dicts.
    quality_rows = []
    for slim, raw in zip(out, raw_atm_quotes):
        q = dict(slim)
        q["bid"] = raw.get("bid")
        q["ask"] = raw.get("ask")
        q["mid"] = raw.get("mid")
        quality_rows.append(q)
    ok, reason = snapshot_quality(spot, quality_rows)
    if not ok:
        raise SnapshotRejected(reason)
    return spot, out


def parse(raw, now=None):
    d = raw["data"]
    spot = finite_price(d["current_price"])
    if spot is None:
        raise SpotUnavailable("file spot is missing or NaN")
    now = now_et(now)
    grouped = {}
    for o in d["options"]:
        m = SYMBOL.match(o.get("option", ""))
        if not m:
            continue
        exp = datetime.strptime(m.group(2), "%y%m%d").date()
        clock = contract_clock(exp, now)
        if clock is None:
            continue
        days, T = clock
        grouped.setdefault((exp, days, T), []).append((o, m))
    out = []
    for (exp, days, T), items in grouped.items():
        calls, puts = [], []
        for o, m in items:
            row = {
                "strike": int(m.group(4)) / 1000.0,
                "openInterest": o.get("open_interest") or 0,
                "impliedVolatility": o.get("iv") or 0,
                "bid": o.get("bid"),
                "ask": o.get("ask"),
                "lastPrice": o.get("last") or o.get("lastPrice"),
            }
            (calls if m.group(3) == "C" else puts).append(row)
        # reuse the Yahoo resolver on dict-like rows
        class _Frame:
            def __init__(self, rows):
                self._rows = rows
            def iterrows(self):
                for i, r in enumerate(self._rows):
                    yield i, r
        resolved, _ = resolve_chain_iv(
            _collect_side(_Frame(calls), True),
            _collect_side(_Frame(puts), False),
            spot, T,
        )
        for row in resolved:
            out.append({
                "call": row["call"],
                "strike": row["strike"],
                "T": T,
                "days": days,
                "iv": row["iv"],
                "oi": row["oi"],
            })
    return spot, out


def bs_terms(S, K, T, iv):
    """Black-Scholes d1, d2, and gamma. Returns None if inputs cannot support the formula."""
    if T is None or iv is None or S is None or K is None:
        return None
    if T <= 0 or iv <= 0 or S <= 0 or K <= 0:
        return None
    sq = iv * math.sqrt(T)
    d1 = (math.log(S / K) + (RATE + 0.5 * iv * iv) * T) / sq
    d2 = d1 - sq
    phi = math.exp(-0.5 * d1 * d1) / math.sqrt(2.0 * math.pi)
    gamma_v = phi / (S * iv * math.sqrt(T))
    return {"d1": d1, "d2": d2, "gamma": gamma_v, "phi": phi}


def gamma(S, K, T, iv):
    terms = bs_terms(S, K, T, iv)
    if terms is None:
        d1 = (math.log(S / K) + (RATE + 0.5 * iv * iv) * T) / (iv * math.sqrt(T))
        return math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi) / (S * iv * math.sqrt(T))
    return terms["gamma"]


def gex_of(o, S):
    """Dollar gamma exposure per 1% move. Calls positive, puts negative
    (assumes dealers are long calls and short puts)."""
    g = gamma(S, o["strike"], o["T"], o["iv"]) * o["oi"] * CONTRACT * S * S * 0.01
    return g if o["call"] else -g


def greeks(S, K, T, iv):
    """Returns (vanna, charm_per_day) for one option (same formula for calls and puts)."""
    sq = math.sqrt(T)
    d1 = (math.log(S / K) + (RATE + 0.5 * iv * iv) * T) / (iv * sq)
    d2 = d1 - iv * sq
    phi = math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi)
    vanna = -phi * d2 / iv
    charm = -phi * (2 * RATE * T - d2 * iv * sq) / (2 * T * iv * sq) / 365.0
    return vanna, charm


def charm_vanna_of(o, S):
    """Dealer charm and vanna notionals. Same sign convention as GEX: calls +, puts -."""
    van, ch = greeks(S, o["strike"], o["T"], o["iv"])
    sign = 1.0 if o["call"] else -1.0
    charm = sign * ch * o["oi"] * CONTRACT * S
    vanna = sign * van * o["oi"] * CONTRACT * S * 0.01
    return charm, vanna


HEAT_BUCKETS = (
    ("0d", 0, 0),
    ("1d", 1, 1),
    ("2d", 2, 2),
    ("3d", 3, 3),
    ("1w", 4, 7),
    ("2w", 8, 14),
    ("1m", 15, 45),
)

GREEK_BUCKETS = (
    ("0DTE", 0, 0),
    ("1-7D", 1, 7),
    ("8-14D", 8, 14),
    ("15-45D", 15, 45),
)


def listed_days(opts):
    return sorted({max(int(o.get("days", 0)), 0) for o in opts})


def heatmap_buckets(opts):
    """Calendar buckets, with a holiday-week fold so a Friday weekly shifted
    onto day 15/16 still lands in 2w when 8-14 has no listed expiry.

    Empty buckets (weekend, holiday, expired 0DTE) are dropped so the heatmap
    only shows expiries that actually exist in this snapshot.
    """
    days = set(listed_days(opts))
    buckets = list(HEAT_BUCKETS)
    two_week_empty = not any(8 <= d <= 14 for d in days)
    shifted_weekly = any(d in (15, 16) for d in days)
    if two_week_empty and shifted_weekly:
        buckets = [
            ("0d", 0, 0),
            ("1d", 1, 1),
            ("2d", 2, 2),
            ("3d", 3, 3),
            ("1w", 4, 7),
            ("2w", 8, 16),
            ("1m", 17, 45),
        ]
    present = []
    omitted = []
    for name, lo, hi in buckets:
        hit = sorted(d for d in days if lo <= d <= hi)
        if hit:
            present.append((name, lo, hi, hit))
        else:
            omitted.append({"bucket": name, "lo": lo, "hi": hi})
    if not present:
        present = [(name, lo, hi, []) for name, lo, hi in buckets]
    return present, omitted


def iv_group_is_placeholder(grp, spot=None):
    """True when an expiry's IV row is a flat Yahoo 25% stub, not a smile."""
    if not grp:
        return True
    ivs = [o["iv"] for o in grp if finite_number(o.get("iv")) is not None]
    if len(ivs) < 3:
        return True
    share25 = sum(1 for v in ivs if is_yahoo_placeholder_iv(v)) / len(ivs)
    mean = sum(ivs) / len(ivs)
    std = math.sqrt(sum((x - mean) ** 2 for x in ivs) / len(ivs))
    if share25 >= 0.80 and std < 0.012:
        return True
    days = grp[0].get("days", 0)
    if days == 0 and share25 >= 0.30:
        atm = None
        if spot is not None:
            ks = [o["strike"] for o in grp]
            k0 = min(ks, key=lambda x: abs(x - spot))
            atm_ivs = [o["iv"] for o in grp if o["strike"] == k0]
            if atm_ivs:
                atm = sum(atm_ivs) / len(atm_ivs)
        if atm is None or abs(atm - YAHOO_PLACEHOLDER_IV) > 0.03:
            return True
        if std < 0.008:
            return True
    return False


def zero_dte_status(opts, spot=None, now=None):
    """Describe whether 0DTE is live, closed, missing, or a placeholder IV row."""
    now = now_et(now)
    grp = [o for o in opts if int(o.get("days", -1)) == 0]
    after_close = now.hour > OPTION_CLOSE_HOUR or (
        now.hour == OPTION_CLOSE_HOUR and now.minute >= OPTION_CLOSE_MINUTE
    )
    weekend = now.weekday() >= 5
    if grp:
        if iv_group_is_placeholder(grp, spot=spot):
            return {
                "status": "placeholder",
                "note": "0DTE implied volatility was a flat 25% placeholder, so that row is omitted from the volatility surface.",
            }
        return {"status": "live", "note": "0DTE options are in this snapshot."}
    if after_close or weekend:
        return {
            "status": "closed",
            "note": "0DTE is omitted because today's options have already expired or the cash market is closed.",
        }
    return {
        "status": "missing",
        "note": "0DTE is omitted because no same-day QQQ expiry is listed (weekend or holiday).",
    }


def greek_buckets(opts):
    """Same holiday-week fold as the heatmap so a shifted Friday weekly is not blank."""
    days = set(listed_days(opts))
    buckets = list(GREEK_BUCKETS)
    if not any(8 <= d <= 14 for d in days) and any(d in (15, 16) for d in days):
        buckets = (
            ("0DTE", 0, 0),
            ("1-7D", 1, 7),
            ("8-14D", 8, 16),
            ("15-45D", 17, 45),
        )
    return buckets


def greek_matrix(spot, opts):
    """Net GEX / Charm / Vanna by expiry bucket. Charm and Vanna stay experimental."""
    rows = []
    for name, lo, hi in greek_buckets(opts):
        gex_v = charm_v = vanna_v = 0.0
        n = 0
        days_hit = set()
        for o in opts:
            d = max(int(o.get("days", 0)), 0)
            if lo <= d <= hi:
                gex_v += gex_of(o, spot)
                ch, van = charm_vanna_of(o, spot)
                charm_v += ch
                vanna_v += van
                n += 1
                days_hit.add(d)
        rows.append({
            "bucket": name,
            "gex": round(gex_v / 1e6, 2),
            "charm": round(charm_v / 1e6, 2),
            "vanna": round(vanna_v / 1e6, 2),
            "contracts": n,
            "days": sorted(days_hit),
            "experimental": ["charm", "vanna"],
        })
    return rows


def atm_bs_sample(spot, opts):
    """ATM Black-Scholes inputs from the nearest listed expiry with usable IV."""
    if not opts:
        return None
    usable = [o for o in opts if not is_yahoo_placeholder_iv(o.get("iv"))]
    pool = usable or list(opts)
    days = min(o["days"] for o in pool)
    near = [o for o in pool if o["days"] == days]
    k0 = min({o["strike"] for o in near}, key=lambda x: abs(x - spot))
    at = [o for o in near if o["strike"] == k0]
    iv = sum(o["iv"] for o in at) / len(at)
    T = at[0]["T"]
    terms = bs_terms(spot, k0, T, iv)
    if terms is None:
        return None
    call_oi = sum(o["oi"] for o in at if o["call"])
    put_oi = sum(o["oi"] for o in at if not o["call"])
    return {
        "S": round(spot, 4),
        "K": k0,
        "T": T,
        "sigma": iv,
        "d1": terms["d1"],
        "d2": terms["d2"],
        "gamma": terms["gamma"],
        "oi": call_oi + put_oi,
        "call_oi": call_oi,
        "put_oi": put_oi,
        "days": days,
        "rate": RATE,
    }


def pick_walls(scores, biggest_first=True):
    """Top N strikes by score, skipping strikes too close to one already picked."""
    chosen = []
    for k in sorted(scores, key=lambda k: scores[k], reverse=biggest_first):
        if all(abs(k - c) >= MIN_GAP for c in chosen):
            chosen.append(k)
        if len(chosen) == N_WALLS:
            break
    return chosen


def expected_move(spot, opts):
    """1-day expected move in QQQ dollars, from at-the-money implied volatility."""
    cands = [o for o in opts if o["days"] >= 1] or opts
    dmin = min(o["days"] for o in cands)
    near = [o for o in cands if o["days"] == dmin]
    k = min({o["strike"] for o in near}, key=lambda x: abs(x - spot))
    ivs = [o["iv"] for o in near if o["strike"] == k]
    iv = sum(ivs) / len(ivs)
    return spot * iv * math.sqrt(1 / 252), iv


def levels(spot, opts):
    by_strike = {}
    for o in opts:
        s = by_strike.setdefault(o["strike"], {"call": 0.0, "put": 0.0, "charm": 0.0, "vanna": 0.0})
        v = gex_of(o, spot)
        van, ch = greeks(spot, o["strike"], o["T"], o["iv"])
        sign = 1 if o["call"] else -1
        s["charm"] += sign * ch * o["oi"] * CONTRACT * spot
        s["vanna"] += sign * van * o["oi"] * CONTRACT * spot * 0.01
        if o["call"]:
            s["call"] += v
        else:
            s["put"] += v

    # call walls = resistance, so only strikes above price; put walls = support, so only strikes below price
    above = {k: v["call"] for k, v in by_strike.items() if k >= spot} or {k: v["call"] for k, v in by_strike.items()}
    below = {k: v["put"] for k, v in by_strike.items() if k <= spot} or {k: v["put"] for k, v in by_strike.items()}
    call_walls = pick_walls(above)
    put_walls = pick_walls(below, biggest_first=False)
    king = max(by_strike, key=lambda k: abs(by_strike[k]["call"] + by_strike[k]["put"]))
    net = sum(v["call"] + v["put"] for v in by_strike.values())

    # charm and vanna levels: biggest absolute net strike within +/-10% of price (experimental)
    near = {k: v for k, v in by_strike.items() if abs(k - spot) <= 0.10 * spot}
    charm_lvl = max(near, key=lambda k: abs(near[k]["charm"])) if near else None
    vex_lvl = max(near, key=lambda k: abs(near[k]["vanna"])) if near else None

    # Gamma flip: sweep price, find where total GEX crosses zero (closest to spot)
    pts = []
    steps = 80
    for i in range(steps + 1):
        S = spot * (0.92 + 0.16 * i / steps)
        pts.append((S, sum(gex_of(o, S) for o in opts)))
    flip = None
    best = None
    for (s1, g1), (s2, g2) in zip(pts, pts[1:]):
        if g1 == 0 or (g1 < 0) != (g2 < 0):
            x = s1 if g1 == g2 else s1 + (s2 - s1) * (0 - g1) / (g2 - g1)
            if best is None or abs(x - spot) < best:
                best, flip = abs(x - spot), x
    em, iv = expected_move(spot, opts)
    return {
        "call_walls": call_walls, "put_walls": put_walls, "king": king,
        "charm": charm_lvl, "vex": vex_lvl,
        "flip": flip, "net": net, "by_strike": by_strike, "em": em, "iv": iv,
    }


def market_state(now=None):
    """Is the US stock market open right now, and which day's close is the data from?"""
    try:
        return expected_session_date(now)
    except Exception:
        return None, None


def ask_mnq(spot):
    is_open, day = market_state()
    print()
    print("=" * 58)
    print(" ONE NUMBER NEEDED")
    print(" Asset : MNQ (Micro E-mini Nasdaq-100 futures)")
    print(" Chart : 1-minute candles")
    if is_open is None:
        print(" Type  : MNQ's price at 3:59 PM ET (or right now if 9:30-4:00)")
    elif is_open:
        print(" The stock market is OPEN right now.")
        print(" Type  : MNQ's current price (the price on your chart now)")
    else:
        print(" The stock market is CLOSED.")
        print(f" Find  : the 3:59 PM candle on {day:%A %b %d}")
        print("         (ET, same clock as Toronto)")
        print(" Type  : that candle's CLOSE (the C number when you hover)")
    print("=" * 58)
    while True:
        raw = input(" MNQ price: ").strip().replace(",", "")
        try:
            v = float(raw)
        except ValueError:
            print(" Numbers only, like 28126.50. Try again.")
            continue
        if 20 < v / spot < 80:
            return v
        print(f" That does not look like an MNQ price. MNQ should be around {spot * 41:,.0f}. Try again.")


def main():
    args = sys.argv[1:]
    path = args[args.index("--file") + 1] if "--file" in args else None
    mnq = float(args[args.index("--mnq") + 1]) if "--mnq" in args else None
    try:
        if path:
            spot, opts = parse(load(path))
        else:
            spot, opts = load_yahoo()
    except SnapshotRejected as e:
        print("Skipping junk options snapshot:", e)
        print("Keeping any previous levels. The next run will retry.")
        sys.exit(0)
    except SpotUnavailable as e:
        print("QQQ price not available from Yahoo right now:", e)
        print("Keeping the old levels.")
        sys.exit(0)
    except Exception as e:
        print("Could not get the options data:", e)
        print("Send me this error message and I will fix it.")
        sys.exit(1)
    if not opts:
        print("No usable options found in the data.")
        sys.exit(1)
    if mnq is None:
        mnq = ask_mnq(spot)
    ratio = mnq / spot
    L = levels(spot, opts)

    def conv(q):
        return q * ratio

    print()
    print(f"QQQ price: {spot:.2f}   MNQ price: {mnq:.2f}   ratio: {ratio:.3f}")
    print(f"Options used: {len(opts)}   Net GEX: {L['net'] / 1e9:+.2f} billion per 1% move")
    print("Regime:", "positive gamma (price tends to chop/pin)" if L["net"] > 0
          else "negative gamma (moves tend to speed up)")
    print()
    def nm(base, i):
        return base if i == 0 else f"{base} {i + 1}"

    rows = []
    for i, q in enumerate(L["call_walls"]):
        rows.append((nm("Call Wall", i), q))
    for i, q in enumerate(L["put_walls"]):
        rows.append((nm("Put Wall", i), q))
    rows.append(("King", L["king"]))
    if L["flip"]:
        rows.append(("G-Flip", L["flip"]))
    if L["charm"]:
        rows.append(("Charm", L["charm"]))
    if L["vex"]:
        rows.append(("VEX", L["vex"]))
    em_pts = conv(L["em"])

    print(f"{'Level':<12}{'MNQ price':>12}{'QQQ strike':>12}")
    for name, q in sorted(rows, key=lambda r: -r[1]):
        print(f"{name:<12}{conv(q):>12.2f}{q:>12.2f}")
    if not L["flip"]:
        print("(No gamma flip found within +/-8% of price.)")
    print()
    print(f"Expected move today: +/-{em_pts:.0f} MNQ points (ATM implied vol {L['iv'] * 100:.1f}%)")
    print("Charm and VEX are EXPERIMENTAL: not yet checked against any other source.")
    print()
    print("Line to paste into the indicator:")
    print(";".join(f"{n}|{conv(q):.2f}|{q:.2f}" for n, q in rows))


if __name__ == "__main__":
    main()
