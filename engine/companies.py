"""
Builds docs/data/companies.json (Company news page).
 - Weights: Invesco's official daily QQQ holdings list (Yahoo top-10 list as backup)
 - Prices: Yahoo (delayed a few minutes)
 - MNQ points = weight x stock % move x MNQ price
Nothing is estimated except that QQQ is used as a stand-in for the Nasdaq-100.
"""
import json, os, re, sys, urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import yfinance as yf

sys.path.insert(0, os.path.dirname(__file__))
import quotes

OUT = os.path.join(os.path.dirname(__file__), "..", "docs", "data", "companies.json")
INV = ("https://dng-api.invesco.com/cache/v1/accounts/en_US/shareclasses/QQQ/holdings/fund"
       "?idType=ticker&interval=daily&productType=ETF")
ET = ZoneInfo("America/New_York")

# Names used to keep a headline on the ticker it is actually about.
COMPANY_NAMES = {
    "AAPL": ["apple"],
    "MSFT": ["microsoft"],
    "NVDA": ["nvidia"],
    "AMZN": ["amazon"],
    "AVGO": ["broadcom"],
    "META": ["meta", "facebook"],
    "MU": ["micron"],
    "TSLA": ["tesla"],
    "GOOGL": ["google", "alphabet"],
    "GOOG": ["google", "alphabet"],
    "INTC": ["intel"],
    "ASML": ["asml"],
    "AMD": ["amd"],
    "NFLX": ["netflix"],
    "COST": ["costco"],
    "ADBE": ["adobe"],
    "CSCO": ["cisco"],
    "QCOM": ["qualcomm"],
    "INTU": ["intuit"],
    "AMAT": ["applied materials"],
    "TXN": ["texas instruments"],
    "AMGN": ["amgen"],
    "ISRG": ["intuitive surgical"],
    "BKNG": ["booking"],
    "PEP": ["pepsi", "pepsico"],
    "HON": ["honeywell"],
    "SBUX": ["starbucks"],
    "SPCX": ["spacex", "space exploration"],
}
GENERIC_NAME_WORDS = {
    "inc", "corp", "corporation", "company", "companies", "platforms",
    "technologies", "technology", "holdings", "group", "the", "class",
    "ltd", "limited", "plc", "space", "advanced", "micro", "american",
}
OTHER_COMPANIES = {
    "intel": "INTC", "intc": "INTC",
    "google": "GOOGL", "alphabet": "GOOGL", "googl": "GOOGL", "goog": "GOOGL",
    "asml": "ASML",
    "amd": "AMD",
    "netflix": "NFLX", "nflx": "NFLX",
    "apple": "AAPL", "aapl": "AAPL",
    "microsoft": "MSFT", "msft": "MSFT",
    "nvidia": "NVDA", "nvda": "NVDA",
    "amazon": "AMZN", "amzn": "AMZN",
    "broadcom": "AVGO", "avgo": "AVGO",
    "meta": "META", "facebook": "META",
    "micron": "MU",
    "tesla": "TSLA", "tsla": "TSLA",
}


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


def _live():
    try:
        import live
        return live
    except Exception:
        return None


def reliable_company_news(title="", source="", link=""):
    """Keep wire / major-outlet company news. Same exact-name and host matching as live.py."""
    live = _live()
    src = source or ""
    url = link or ""
    low_src = src.lower()
    low_url = url.lower()
    if "reddit.com" in low_url or low_src.strip() in ("reddit", "r/"):
        return False
    if "video" in low_src or "prediction market" in low_src:
        return False
    if live is None:
        return False
    try:
        if live.opinion_source(src, url, title):
            return False
        if not live.reliable_source(src, url):
            return False
        if live.clickbait_headline(title) and not live.hard_reported_news(title):
            return False
        return True
    except Exception:
        return False


def _news_fields(it):
    c = it.get("content", it) if isinstance(it, dict) else {}
    title = c.get("title") or it.get("title") or ""
    url = ((c.get("canonicalUrl") or {}).get("url")) or c.get("link") or it.get("link") or ""
    pub = ((c.get("provider") or {}).get("displayName")) or c.get("publisher") or it.get("publisher") or ""
    ts = None
    raw_ts = c.get("pubDate") or it.get("providerPublishTime") or c.get("providerPublishTime")
    if isinstance(raw_ts, (int, float)) and raw_ts > 0:
        ts = float(raw_ts)
        if ts > 1e12:
            ts /= 1000.0
    elif isinstance(raw_ts, str) and raw_ts:
        try:
            ts = datetime.fromisoformat(raw_ts.replace("Z", "+00:00")).timestamp()
        except Exception:
            ts = None
    published = ""
    if ts:
        published = datetime.fromtimestamp(ts, ET).strftime("%a %-I:%M %p ET")
    return title, url, pub, ts, published


def headline_score(title, ticker, name=""):
    """Higher is more on-ticker. Negative means another company owns the headline."""
    t = " " + re.sub(r"[^a-z0-9 ]", " ", (title or "").lower()) + " "
    tick = (ticker or "").lower()
    names = list(COMPANY_NAMES.get(ticker, []))
    if name:
        first = re.sub(r"[^a-z0-9 ]", " ", name.lower()).split()
        if first and first[0] not in GENERIC_NAME_WORDS and len(first[0]) >= 4:
            names.append(first[0])
    own = False
    if tick and f" {tick} " in t:
        own = True
    for n in names:
        n = n.strip().lower()
        if n and f" {n} " in t:
            own = True
    foreign = []
    for word, other in OTHER_COMPANIES.items():
        if other == ticker:
            continue
        if f" {word} " in t:
            foreign.append(other)
    if own:
        return 5
    if foreign:
        return -5
    return 1


def news_for(t, ticker="", name="", n=2, items=None):
    """Keep on-ticker headlines from reliable sources, and stamp publish times."""
    try:
        raw = items if items is not None else []
        if items is None:
            try:
                raw = list(t.news or [])
            except Exception:
                raw = []
        scored = []
        for it in raw[:30]:
            try:
                title, url, pub, ts, published = _news_fields(it if isinstance(it, dict) else {})
                if not title:
                    continue
                if not reliable_company_news(title, pub, url):
                    continue
                score = headline_score(title, ticker, name)
                if score < 5:
                    continue
                scored.append((score, ts or 0, {
                    "title": title, "url": url, "source": pub, "tag": tag(title),
                    "published": published, "ts": ts,
                }))
            except Exception:
                continue
        scored.sort(key=lambda x: (-x[0], -x[1]))
        return [row[2] for row in scored[:n]]
    except Exception as ex:
        print("company news skipped:", ticker, ex)
        return []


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


def tile_from_quote(sym, name, w, mnq, ticker=None, now=None):
    t = ticker if ticker is not None else yf.Ticker(sym)
    snap = quotes.session_change(t, now=now)
    if snap["price"] is None or snap["chg_pct"] is None:
        raise ValueError(f"no usable session change for {sym}")
    chg = float(snap["chg_pct"])
    pts = w * chg / 100 / 100 * mnq
    return {
        "ticker": sym, "name": name, "weight": round(w, 2),
        "price": round(float(snap["price"]), 2),
        "chg": round(chg, 2), "pts": round(float(pts), 1),
        "prev": None if snap["prev"] is None else round(float(snap["prev"]), 2),
        "price_source": snap["price_source"], "prev_source": snap["prev_source"],
        "news": news_for(t, ticker=sym, name=name),
    }, pts


def run(levels):
    now = datetime.now(ET)
    fallback = float(levels["mnq_price"])
    mnq, mnq_src = quotes.live_price("MNQ=F", fallback=fallback, now=now)
    if mnq is None:
        mnq, mnq_src = fallback, "levels snapshot"
    src, asof, rows = weights()
    top = rows[:8]
    tiles, total = [], 0.0
    for sym, name, w in top:
        try:
            tile, pts = tile_from_quote(sym, name, w, mnq, now=now)
            total += pts
            tiles.append(tile)
        except Exception as e:
            print("price fail", sym, e)
    up = sum(1 for t in tiles if t["chg"] > 0)
    down = sum(1 for t in tiles if t["chg"] < 0)
    agree = "Mixed" if min(up, down) >= 3 else ("Mostly up" if up > down else "Mostly down")
    data = {
        "updated_et": now.strftime("%Y-%m-%d %H:%M"), "weights_source": src, "weights_date": asof,
        "mnq_price": round(float(mnq), 2), "mnq_source": mnq_src,
        "total_pts": round(total, 1), "up": up, "down": down, "agree": agree,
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
