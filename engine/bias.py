"""
Builds docs/data/bias.json (the Daily bias page) from:
  - the gamma levels already calculated (levels.json data)
  - MNQ daily prices and the VIX from Yahoo (free)
  - this week's US economic calendar (free JSON feed)
Every rule below is simple and written out so it can be checked and tuned.
Nothing here is a prediction. It describes the setup.
"""
import json, os, urllib.request
from datetime import datetime, timedelta

OUT = os.path.join(os.path.dirname(__file__), "..", "docs", "data", "bias.json")
CAL_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

EXPLAIN = [
    ("non-farm", "Jobs report. One of the biggest movers of the month."),
    ("nonfarm", "Jobs report. One of the biggest movers of the month."),
    ("cpi", "Inflation report. Changes what people expect the Fed to do."),
    ("ppi", "Wholesale inflation. Can move price if it surprises."),
    ("pce", "The Fed's favorite inflation number."),
    ("fomc", "The Fed's rate decision or minutes. Big mover."),
    ("fed chair", "The Fed chair speaking. Every word can move price."),
    ("powell", "The Fed chair speaking. Every word can move price."),
    ("unemployment claims", "Weekly jobs number. Usually small, bigger if it surprises."),
    ("retail sales", "How much people spent. Shows if the economy is strong."),
    ("gdp", "Size of the economy. Moves price if far from forecast."),
    ("ism", "Business health survey. Can move price on a surprise."),
    ("jolts", "Job openings. Watched by the Fed."),
    ("consumer confidence", "How people feel about spending."),
    ("sentiment", "How people feel about spending."),
    ("adp", "Private jobs estimate. Often moves before the official jobs report."),
]


def pct(a, b):
    return (a / b - 1) * 100 if b else 0.0


def explain(title):
    t = title.lower()
    for k, v in EXPLAIN:
        if k in t:
            return v
    return "US economic report. It can move price at the release."


def fetch_news(now_et):
    """Returns (ok, items). Never raises."""
    try:
        from zoneinfo import ZoneInfo
        req = urllib.request.Request(CAL_URL, headers={"User-Agent": "Mozilla/5.0"})
        raw = json.loads(urllib.request.urlopen(req, timeout=20).read().decode())
        items = []
        for e in raw:
            if e.get("country") != "USD" or e.get("impact") not in ("High", "Medium"):
                continue
            dt = datetime.fromisoformat(e["date"]).astimezone(ZoneInfo("America/New_York"))
            if now_et - timedelta(hours=2) <= dt <= now_et + timedelta(hours=30):
                items.append({"dt": dt, "time": dt.strftime("%a %-I:%M %p"), "impact": e["impact"],
                              "title": e.get("title", ""), "line": explain(e.get("title", "")),
                              "forecast": e.get("forecast", ""), "previous": e.get("previous", "")})
        items.sort(key=lambda x: x["dt"])
        for i in items:
            del i["dt"]
        return True, items
    except Exception as ex:
        return False, [str(ex)[:120]]


def build(levels, daily, vix, news_ok, news):
    """levels: dict from levels.json. daily: DataFrame of MNQ daily (Open/High/Low/Close). vix: DataFrame."""
    price = levels["mnq_price"]
    by = {l["name"]: l["mnq"] for l in levels["levels"]}
    flip = by.get("G-Flip")
    regime = levels["regime"]
    em = levels["expected_move_mnq"]
    calls = sorted([l["mnq"] for l in levels["levels"] if l["name"].startswith("Call Wall")])
    puts = sorted([l["mnq"] for l in levels["levels"] if l["name"].startswith("Put Wall")])

    closes = list(daily["Close"].dropna())
    highs = list(daily["High"].dropna())
    lows = list(daily["Low"].dropna())
    s_close, p_close = closes[-1], closes[-2]
    p_hi, p_lo = highs[-2], lows[-2]
    ch5 = pct(closes[-1], closes[-6]) if len(closes) >= 6 else 0.0
    ath = max(highs[-250:])
    from_ath = pct(price, ath)

    vc = list(vix["Close"].dropna())
    vix_lvl, vix_ch = (vc[-1], pct(vc[-1], vc[-2])) if len(vc) >= 2 else (None, 0.0)

    # --- auction state: where did the last session close compared with the session before it
    if p_lo <= s_close <= p_hi:
        auction, auction_sub = "Balanced", "Responsive \u00b7 last close inside the prior range"
    elif s_close > p_hi:
        auction, auction_sub = "Imbalanced", "Initiative buying \u00b7 closed above the prior range"
    else:
        auction, auction_sub = "Imbalanced", "Initiative selling \u00b7 closed below the prior range"

    # --- structure
    if from_ath > -1.5:
        structure = "Near ATH"
    elif ch5 < -3:
        structure = "Dumping"
    else:
        structure = "Ranging" if abs(ch5) < 2 else ("Trending up" if ch5 > 0 else "Trending down")

    # --- bias score (each rule is +1 / -1 / 0)
    score, reasons = 0, {}
    if flip:
        up = price > flip
        score += 1 if up else -1
        reasons["flip"] = ("above" if up else "below")
    score += 1 if ch5 > 0.5 else (-1 if ch5 < -0.5 else 0)
    score += 1 if s_close > p_close else -1
    if vix_lvl is not None:
        score += -1 if vix_ch > 5 else (1 if vix_ch < -5 else 0)
    bias = "Bullish" if score >= 2 else ("Bearish" if score <= -2 else "Neutral")
    confidence = "High" if abs(score) >= 3 else ("Medium" if abs(score) == 2 else "Low")

    # --- expected day type
    if regime == "positive" and auction == "Balanced":
        day = "Range"
    elif regime != "positive" and auction == "Imbalanced":
        day = "Trend"
    else:
        day = "Balanced"

    # --- words
    pos = regime == "positive"
    dist = (price - flip) if flip else 0
    s_reg = ("Positive gamma: dealers buy dips and sell rips, so price tends to chop and pin. "
             if pos else "Negative gamma: dealers chase moves, so price can speed up and run. ")
    if flip:
        s_reg += f"The gamma flip is {abs(round(dist)):,} pts {'below' if dist >= 0 else 'above'} price, and it decides which way this leans."
    expect = (f"{s_reg} Options expect about \u00b1{em} pts today.")
    why = [
        (f"Gamma is {'positive' if pos else 'negative'} and price is {abs(round(dist)):,} pts {'above' if dist >= 0 else 'below'} the gamma flip." if flip else f"Gamma is {'positive' if pos else 'negative'}."),
        f"Last 5 sessions: {ch5:+.1f}%. The last session closed {'inside' if auction == 'Balanced' else 'outside'} the one before it, so {'the market has been balanced' if auction == 'Balanced' else 'one side has been in control'}.",
        (f"VIX is {vix_lvl:.1f} ({vix_ch:+.1f}% on the day), {'rising, which is cautious' if vix_ch > 5 else 'falling, which is calm' if vix_ch < -5 else 'steady'}."
         if vix_lvl is not None else "VIX was not available."),
    ]
    why_read = (f"The last session {'stayed in' if auction == 'Balanced' else 'broke out of'} the prior range, "
                f"so the auction is {'balanced and responsive' if auction == 'Balanced' else 'imbalanced and initiative-driven'}. "
                f"Gamma is {'positive' if pos else 'negative'}, which {'favors rotation back to value' if pos else 'favors continuation once a level breaks'}. "
                f"Price is {'above' if reasons.get('flip') == 'above' else 'below'} the gamma flip. "
                f"Lean: {bias.lower()}, with {confidence.lower()} confidence. "
                "Order flow decides; confirm at the levels.")

    # --- trend zones from the walls
    ups = [c for c in calls if c > price][:2]
    dns = [p for p in reversed(puts) if p < price][:2]
    zone_up = [round(ups[0], 2), round(ups[-1], 2)] if ups else None
    zone_dn = [round(dns[-1], 2), round(dns[0], 2)] if dns else None
    below_levels = [v for v in by.values() if v < price]
    above_levels = [v for v in by.values() if v > price]
    fail_up = max(below_levels) if below_levels else None   # bullish idea fails below this
    fail_dn = min(above_levels) if above_levels else None   # bearish idea fails above this

    watch = [{"name": n, "mnq": by[n]} for n in ("Call Wall", "G-Flip", "Put Wall") if n in by]

    return {
        "generated_et": levels["generated_et"],
        "price": price,
        "bias": bias, "expected_day": day, "confidence": confidence, "score": score,
        "expect": expect, "why": why, "why_read": why_read,
        "watch": watch,
        "tiles": {
            "regime": "Positive gamma" if pos else "Negative gamma",
            "net_gex_billion": levels["net_gex_billion"],
            "vix": None if vix_lvl is None else {"level": round(vix_lvl, 1), "change_pct": round(vix_ch, 1)},
            "auction": auction, "auction_sub": auction_sub,
            "structure": structure, "ch5_pct": round(ch5, 1), "from_ath_pct": round(from_ath, 1),
            "expected_move": em,
        },
        "trend": {"up": zone_up, "down": zone_dn, "fail_if_below": fail_up, "fail_if_above": fail_dn},
        "news": {"ok": news_ok, "items": news if news_ok else [], "error": None if news_ok else (news[0] if news else "")},
    }


def write(levels):
    import yfinance as yf
    from zoneinfo import ZoneInfo
    now_et = datetime.now(ZoneInfo("America/New_York"))
    daily = yf.Ticker("MNQ=F").history(period="1y", interval="1d")
    vix = yf.Ticker("^VIX").history(period="10d", interval="1d")
    ok, news = fetch_news(now_et)
    data = build(levels, daily, vix, ok, news)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(data, f, indent=1)
    return data
