import json, os, yfinance as yf
out = {}
t = yf.Ticker("TTWO")
for name, per, iv in [("d1y", "1y", "1d"), ("m5_5d", "5d", "5m")]:
    h = t.history(period=per, interval=iv)
    out[name] = [[str(i), round(r.Open,2), round(r.High,2), round(r.Low,2), round(r.Close,2)] for i, r in h.iterrows()]
os.makedirs("probe", exist_ok=True)
json.dump(out, open("probe/ttwo.json", "w"))
print({k: len(v) for k, v in out.items()})

import urllib.request
ff = {}
for n in ["thisweek", "nextweek", "lastweek"]:
    try:
        req = urllib.request.Request(f"https://nfs.faireconomy.media/ff_calendar_{n}.json", headers={"User-Agent": "Mozilla/5.0"})
        d = json.load(urllib.request.urlopen(req, timeout=20))
        ff[n] = {"n": len(d), "sample": [e for e in d if e.get("country") == "USD"][:6]}
    except Exception as e:
        ff[n] = {"error": str(e)[:200]}
json.dump(ff, open("probe/ff.json", "w"), indent=1)
print(json.dumps(ff)[:1500])

# TradingView public calendar feed (has actual numbers)
from datetime import datetime, timedelta, timezone
tv = {}
try:
    a = (datetime.now(timezone.utc) - timedelta(days=6)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    b = (datetime.now(timezone.utc) + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    url = f"https://economic-calendar.tradingview.com/events?from={a}&to={b}&countries=US"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Origin": "https://www.tradingview.com", "Referer": "https://www.tradingview.com/"})
    d = json.load(urllib.request.urlopen(req, timeout=25))
    ev = d.get("result", d)
    tv = {"n": len(ev), "keys": list(ev[0].keys()) if ev else [], "released": [e for e in ev if e.get("actual") is not None and e.get("importance", 0) >= 0][:8], "upcoming": [e for e in ev if e.get("actual") is None][:3]}
except Exception as e:
    tv = {"error": str(e)[:300]}
json.dump(tv, open("probe/tv.json", "w"), indent=1)
print(json.dumps(tv)[:1500])
