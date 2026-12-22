"""
Builds docs/data/companies.json (Company news page).
 - Weights: Invesco's official daily QQQ holdings list (Yahoo top-10 list as backup)
 - Prices: Yahoo (delayed a few minutes)
 - MNQ points = weight x stock % move x MNQ price
Nothing is estimated except that QQQ is used as a stand-in for the Nasdaq-100.
"""
import json, os, urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import yfinance as yf

OUT = os.path.join(os.path.dirname(__file__), "..", "docs", "data", "companies.json")
INV = ("https://dng-api.invesco.com/cache/v1/accounts/en_US/shareclasses/QQQ/holdings/fund"
       "?idType=ticker&interval=daily&productType=ETF")
ET = ZoneInfo("America/New_York")


def weights():
    """Returns (source, as_of, [(ticker, name, weight_pct)]) sorted high to low."""
    try:
        req = urllib.request.Request(INV, headers={"User-Agent": "Mozilla/5.0"})
        j = json.load(urllib.request.urlopen(req, timeout=25))
        rows = [(h["ticker"], h.get("issuerName", h["ticker"]), float(h["percentageOfTotalNetAssets"]))
                for h in j["holdings"] if h.get("percentageOfTotalNetAssets") and h.get("ticker")
                and h.get("securityTypeName", "").lower().startswith("common")]
        if len(rows) >= 20:
            rows.sort(key=lambda r: -r[2])
            return "Invesco official holdings", j.get("effectiveBusinessDate", ""), rows
    except Exception as e:
        print("Invesco failed:", e)
    top = yf.Ticker("QQQ").funds_data.top_holdings
    rows = [(i, str(r.get("Name", i)), float(r["Holding Percent"]) * 100) for i, r in top.iterrows()]
    rows.sort(key=lambda r: -r[2])
    return "Yahoo top-10 list (backup)", "", rows


def tag(text):
    try:
        import live
        return live.sentiment(text)
    except Exception:
        return "neutral"


def news_for(t, n=2):
    out = []
    try:
        for it in (t.news or [])[:n]:
            c = it.get("content", it)
            title = c.get("title") or ""
            url = ((c.get("canonicalUrl") or {}).get("url")) or c.get("link") or ""
            pub = ((c.get("provider") or {}).get("displayName")) or c.get("publisher") or ""
            if title:
                out.append({"title": title, "url": url, "source": pub, "tag": tag(title)})
    except Exception:
        pass
    return out


def earnings_soon(tickers, now):
    """Earnings dates in the next 7 days among the biggest holdings, with before/after market time."""
    res = []
    for sym in tickers:
        try:
            ed = yf.Ticker(sym).get_earnings_dates(limit=4)
            if ed is None or ed.empty:
                continue
            for ts, r in ed.iterrows():
                dt = ts.to_pydatetime().astimezone(ET)
                if now - timedelta(hours=1) <= dt <= now + timedelta(days=7):
                    res.append({"ticker": sym, "when": dt.strftime("%a %b %-d, %-I:%M %p"), "iso": dt.isoformat(),
                                "after_close": dt.hour >= 16, "eps_est": None if r.get("EPS Estimate") != r.get("EPS Estimate") else float(r.get("EPS Estimate"))})
        except Exception:
            continue
    res.sort(key=lambda x: x["iso"])
    return res


def run(levels):
    now = datetime.now(ET)
    mnq = float(levels["mnq_price"])
    src, asof, rows = weights()
    top = rows[:8]
    syms = [r[0] for r in top]
    px = yf.download(syms, period="5d", interval="1d", progress=False, auto_adjust=False)["Close"].dropna(how="all")
    tiles, total = [], 0.0
    for sym, name, w in top:
        try:
            s = px[sym].dropna()
            chg = (s.iloc[-1] / s.iloc[-2] - 1) * 100
            pts = w * chg / 100 / 100 * mnq
            total += pts
            tiles.append({"ticker": sym, "name": name, "weight": round(w, 2), "price": round(float(s.iloc[-1]), 2),
                          "chg": round(float(chg), 2), "pts": round(float(pts), 1), "news": news_for(yf.Ticker(sym))})
        except Exception as e:
            print("price fail", sym, e)
    up = sum(1 for t in tiles if t["chg"] > 0)
    down = sum(1 for t in tiles if t["chg"] < 0)
    agree = "Mixed" if min(up, down) >= 3 else ("Mostly up" if up > down else "Mostly down")
    data = {
        "updated_et": now.strftime("%Y-%m-%d %H:%M"), "weights_source": src, "weights_date": asof,
        "mnq_price": mnq, "total_pts": round(total, 1), "up": up, "down": down, "agree": agree,
        "tiles": tiles, "earnings": earnings_soon([r[0] for r in rows[:25]], now),
    }
    json.dump(data, open(OUT, "w"), indent=1)
    return data


if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.dirname(__file__))
    lv = json.load(open(os.path.join(os.path.dirname(__file__), "..", "docs", "data", "levels.json")))
    d = run(lv)
    print(d["weights_source"], d["total_pts"], [(t["ticker"], t["weight"], t["chg"]) for t in d["tiles"]])
