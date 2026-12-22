"""
Builds docs/data/calendar.json (Economic calendar page) and keeps docs/data/reactions.json
(how many MNQ points price moved in the 5 minutes after each report, saved every time).
Source: TradingView's public calendar feed (has Actual numbers); Forex Factory feed as backup (no Actual).
Only US reports that can move MNQ. No overnight Asia/Europe events.
"""
import json, os, urllib.request
from datetime import datetime, timedelta, timezone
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


def fetch_ff(now):
    out = []
    for e in get("https://nfs.faireconomy.media/ff_calendar_thisweek.json"):
        if e.get("country") != "USD" or e.get("impact") not in ("High", "Medium"):
            continue
        out.append({"dt": datetime.fromisoformat(e["date"]).astimezone(ET), "title": e["title"], "impact": e["impact"],
                    "actual": None, "forecast": e.get("forecast") or None, "previous": e.get("previous") or None, "unit": "", "scale": ""})
    return out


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
        import yfinance as yf
        df = yf.Ticker("MNQ=F").history(period="7d", interval="1m")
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


def run():
    now = datetime.now(ET)
    src = "TradingView calendar feed"
    try:
        ev = fetch_tv(now)
    except Exception as ex:
        print("TV failed:", ex)
        src = "Forex Factory feed (no actual numbers)"
        ev = fetch_ff(now)
    ev.sort(key=lambda e: e["dt"])
    hist = reactions(ev, now)
    rows = []
    for e in ev:
        if e["dt"].hour < 7 or e["dt"].hour >= 19:   # only reports that matter for the US session
            continue
        h = hist.get(e["title"], [])[-4:]
        rows.append({"iso": e["dt"].isoformat(), "day": e["dt"].strftime("%a %b %-d"), "time": e["dt"].strftime("%-I:%M %p"),
                     "title": e["title"], "impact": e["impact"], "why": why(e["title"]),
                     "actual": fmt(e["actual"], e["unit"], e["scale"]), "forecast": fmt(e["forecast"], e["unit"], e["scale"]),
                     "previous": fmt(e["previous"], e["unit"], e["scale"]),
                     "result": verdict(e["title"], e["actual"], e["forecast"]) if e["actual"] is not None else "",
                     "last": [x["pts"] for x in h], "last_n": len(h)})
    json.dump({"updated_et": now.strftime("%Y-%m-%d %H:%M"), "source": src, "events": rows},
              open(os.path.join(D, "calendar.json"), "w"), indent=1)
    return rows


if __name__ == "__main__":
    r = run()
    print(len(r), "events;", sum(1 for x in r if x["actual"]), "with actuals")
