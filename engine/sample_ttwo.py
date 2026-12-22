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
