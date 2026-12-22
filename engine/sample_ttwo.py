import json, os, yfinance as yf
out = {}
t = yf.Ticker("TTWO")
for name, per, iv in [("d1y", "1y", "1d"), ("m5_5d", "5d", "5m")]:
    h = t.history(period=per, interval=iv)
    out[name] = [[str(i), round(r.Open,2), round(r.High,2), round(r.Low,2), round(r.Close,2)] for i, r in h.iterrows()]
os.makedirs("probe", exist_ok=True)
json.dump(out, open("probe/ttwo.json", "w"))
print({k: len(v) for k, v in out.items()})
