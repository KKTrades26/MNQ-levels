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
from datetime import date, datetime, timedelta

MAX_DAYS = 45          # only use expirations within this many days
CONTRACT = 100         # shares per option contract
RATE = 0.04            # rough risk-free rate for the gamma formula
N_WALLS = 4            # how many call walls / put walls to show
MIN_GAP = 3.0          # walls must be at least this many QQQ dollars apart
SYMBOL = re.compile(r"^([A-Z]+)(\d{6})([CP])(\d{8})$")


def load(path):
    with open(path) as f:
        return json.load(f)


def load_yahoo():
    try:
        import yfinance as yf
    except ImportError:
        print("Missing helper. In this black window type:   pip install yfinance")
        print("Then run the script again.")
        sys.exit(1)
    t = yf.Ticker("QQQ")
    closes = t.history(period="5d")["Close"].dropna()
    if closes.empty:
        print("QQQ price not available from Yahoo right now. Keeping the old levels.")
        sys.exit(0)
    spot = float(closes.iloc[-1])
    today = date.today()
    out = []
    for exp in t.options:
        days = (datetime.strptime(exp, "%Y-%m-%d").date() - today).days
        if days < 0 or days > MAX_DAYS:
            continue
        chain = t.option_chain(exp)
        for df, is_call in ((chain.calls, True), (chain.puts, False)):
            for _, r in df.iterrows():
                iv = float(r["impliedVolatility"])
                oi = float(r["openInterest"])
                # skip missing values and junk volatility (Yahoo shows junk when the market is closed)
                if not (0.05 < iv < 3.0) or not (oi > 0):
                    continue
                out.append({
                    "call": is_call,
                    "strike": float(r["strike"]),
                    "T": max(days, 0.5) / 365.0,
                    "days": days,
                    "iv": iv,
                    "oi": oi,
                })
    return spot, out


def parse(raw):
    d = raw["data"]
    spot = float(d["current_price"])
    today = date.today()
    out = []
    for o in d["options"]:
        m = SYMBOL.match(o.get("option", ""))
        if not m:
            continue
        exp = datetime.strptime(m.group(2), "%y%m%d").date()
        days = (exp - today).days
        if days < 0 or days > MAX_DAYS:
            continue
        iv = float(o.get("iv") or 0)
        oi = float(o.get("open_interest") or 0)
        if iv <= 0 or oi <= 0:
            continue
        out.append({
            "call": m.group(3) == "C",
            "strike": int(m.group(4)) / 1000.0,
            "T": max(days, 0.5) / 365.0,
            "days": days,
            "iv": iv,
            "oi": oi,
        })
    return spot, out


def gamma(S, K, T, iv):
    d1 = (math.log(S / K) + (RATE + 0.5 * iv * iv) * T) / (iv * math.sqrt(T))
    return math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi) / (S * iv * math.sqrt(T))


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


def market_state():
    """Is the US stock market open right now, and which day's close is the data from?"""
    try:
        from zoneinfo import ZoneInfo
        now = datetime.now(ZoneInfo("America/New_York"))
    except Exception:
        return None, None
    mins = now.hour * 60 + now.minute
    is_open = now.weekday() < 5 and 9 * 60 + 30 <= mins < 16 * 60
    day = now.date()
    if not is_open and (now.weekday() >= 5 or mins < 9 * 60 + 30):
        day -= timedelta(days=1)
        while day.weekday() >= 5:
            day -= timedelta(days=1)
    return is_open, day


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
