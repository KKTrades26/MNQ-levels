"""One-off connection test. Tries data sources from GitHub's servers and writes what happened to probe/results.json."""
import json, os, re, time, traceback, urllib.request, urllib.error

OUT = os.path.join(os.path.dirname(__file__), "..", "probe", "results.json")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
R = {}


def fetch(name, url, headers=None, maxlen=400):
    t = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*", **(headers or {})})
        with urllib.request.urlopen(req, timeout=25) as r:
            body = r.read()
            R[name] = {"status": r.status, "bytes": len(body), "type": r.headers.get("content-type"),
                       "secs": round(time.time() - t, 1), "head": body[:maxlen].decode("utf-8", "replace")}
            return body
    except urllib.error.HTTPError as e:
        R[name] = {"status": e.code, "error": str(e)[:200]}
    except Exception as e:
        R[name] = {"error": str(e)[:200]}
    return None


def holdings_json(name, body):
    try:
        j = json.loads(body)
        info = {"keys": list(j.keys())[:12] if isinstance(j, dict) else f"list of {len(j)}"}
        rows = None
        if isinstance(j, dict):
            for k, v in j.items():
                if isinstance(v, list) and v and isinstance(v[0], dict):
                    rows = v; info["rows_key"] = k
        elif isinstance(j, list):
            rows = j
        if rows:
            info["rows"] = len(rows); info["first"] = rows[:3]
        R[name]["parsed"] = info
    except Exception as e:
        R[name]["parsed"] = f"not json: {str(e)[:80]}"


def step(name, fn):
    try:
        R[name] = fn()
    except Exception as e:
        R[name] = {"error": (type(e).__name__ + ": " + str(e))[:300], "tb": traceback.format_exc()[-400:]}


# ---------------- QQQ / Nasdaq-100 weights
inv = "https://dng-api.invesco.com/cache/v1/accounts/en_US/shareclasses/QQQ/holdings/fund?idType=ticker&interval=daily&productType=ETF"
b = fetch("invesco_api_daily", inv)
if b: holdings_json("invesco_api_daily", b)
b = fetch("invesco_api_monthly", inv.replace("daily", "monthly"))
if b: holdings_json("invesco_api_monthly", b)
fetch("invesco_csv", "https://www.invesco.com/us/financial-products/etfs/holdings/main/holdings/0?audienceType=Investor&action=download&ticker=QQQ")
fetch("invesco_page", "https://www.invesco.com/us/financial-products/etfs/holdings?audienceType=Investor&ticker=QQQ", maxlen=200)
b = fetch("slickcharts_nasdaq100", "https://www.slickcharts.com/nasdaq100", maxlen=100)
if b:
    html = b.decode("utf-8", "replace")
    rows = re.findall(r"/symbol/([A-Z.]+)\"[^>]*>[^<]*</a></td>\s*<td[^>]*>([\d.]+)%", html)
    R["slickcharts_nasdaq100"]["parsed_rows"] = rows[:5]; R["slickcharts_nasdaq100"]["row_count"] = len(rows)
b = fetch("stockanalysis_qqq", "https://stockanalysis.com/etf/qqq/holdings/", maxlen=100)
if b: R["stockanalysis_qqq"]["has_NVDA"] = b"NVDA" in b
b = fetch("nasdaq_api_ndx", "https://api.nasdaq.com/api/quote/list-type/nasdaq100", headers={"Origin": "https://www.nasdaq.com", "Referer": "https://www.nasdaq.com/"}, maxlen=300)
if b: holdings_json("nasdaq_api_ndx", b)

def inv_top():
    j = json.loads(fetch("invesco_full", inv, maxlen=10))
    rows = j["holdings"]
    top = [(r["ticker"], round(r["percentageOfTotalNetAssets"], 3)) for r in rows[:15]]
    return {"effectiveBusinessDate": j["effectiveBusinessDate"], "n": len(rows), "top15": top,
            "sum_all": round(sum(r["percentageOfTotalNetAssets"] for r in rows), 2),
            "non_stock": [(r["ticker"], r["securityTypeName"], round(r["percentageOfTotalNetAssets"], 3)) for r in rows if r["securityTypeName"] != "Common Stock"][:6]}
step("invesco_top", inv_top)

# ---------------- yfinance
try:
    import yfinance as yf
    def yq():
        t = yf.Ticker("QQQ").funds_data.top_holdings
        return {"rows": len(t), "head": t.head(10).reset_index().to_dict("records")}
    step("yf_qqq_top_holdings", yq)

    def info():
        i = yf.Ticker("TTWO").info
        keys = ["longName", "marketCap", "trailingPE", "forwardPE", "fiftyTwoWeekHigh", "fiftyTwoWeekLow", "beta", "dividendYield",
                "recommendationKey", "recommendationMean", "numberOfAnalystOpinions", "targetMeanPrice", "targetHighPrice",
                "targetLowPrice", "shortPercentOfFloat", "sector", "industry", "longBusinessSummary"]
        return {k: (str(i.get(k))[:80]) for k in keys}
    step("yf_info_TTWO", info)
    step("yf_reco_summary_TTWO", lambda: yf.Ticker("TTWO").recommendations_summary.reset_index().to_dict("records"))
    step("yf_price_targets_TTWO", lambda: {k: str(v) for k, v in yf.Ticker("TTWO").analyst_price_targets.items()})
    step("yf_earnings_dates_TTWO", lambda: yf.Ticker("TTWO").get_earnings_dates(limit=8).reset_index().astype(str).to_dict("records"))
    step("yf_news_TTWO", lambda: [{"title": (n.get("content") or n).get("title"), "keys": list(n.keys())[:6]} for n in yf.Ticker("TTWO").news[:3]])
    step("yf_hist_TTWO_5m", lambda: {"rows": len(yf.Ticker("TTWO").history(period="5d", interval="5m"))})
    step("yf_hist_TTWO_1y", lambda: {"rows": len(yf.Ticker("TTWO").history(period="1y", interval="1d"))})
    step("yf_hist_TTWO_max", lambda: {"rows": len(yf.Ticker("TTWO").history(period="max", interval="1wk"))})
    step("yf_search_take_two", lambda: [{"symbol": q.get("symbol"), "name": q.get("shortname")} for q in yf.Search("take two", max_results=5).quotes])
    step("yf_search_anthropic", lambda: [{"symbol": q.get("symbol"), "name": q.get("shortname")} for q in yf.Search("anthropic", max_results=5).quotes])
    step("yf_ANT_info", lambda: {k: str(yf.Ticker("ANT").info.get(k))[:100] for k in ["longName", "marketCap", "currentPrice", "regularMarketPrice", "quoteType", "exchange", "recommendationKey", "numberOfAnalystOpinions", "targetMeanPrice", "firstTradeDateMilliseconds"]})
    step("yf_ANT_hist", lambda: {"daily_rows": len(yf.Ticker("ANT").history(period="1y", interval="1d")), "m5_rows": len(yf.Ticker("ANT").history(period="5d", interval="5m")), "last": yf.Ticker("ANT").history(period="5d", interval="1d")["Close"].round(2).tolist()})
    step("yf_ANT_earn", lambda: yf.Ticker("ANT").get_earnings_dates(limit=4).reset_index().astype(str).to_dict("records"))
except Exception as e:
    R["yfinance"] = {"error": str(e)[:300]}

os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump(R, open(OUT, "w"), indent=1, default=str)
print(json.dumps({k: (v.get("status") or v.get("error") or "ok") if isinstance(v, dict) else "ok" for k, v in R.items()}, indent=1)[:2000])
