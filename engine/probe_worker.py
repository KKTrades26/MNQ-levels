import json, urllib.request, os
B = "https://empty-hill-c668mnq-helper.keyaank28.workers.dev"
H = {"User-Agent": "Mozilla/5.0", "Origin": "https://kktrades26.github.io"}
res = {}
for name, path in [("root", "/"), ("search", "/search?q=anthropic"), ("quote", "/quote?s=TTWO,ANT,NQ=F"),
                   ("chart", "/chart?s=ANT&range=5d&interval=5m"), ("summary", "/summary?s=TTWO"), ("news", "/news?s=TTWO")]:
    try:
        r = urllib.request.urlopen(urllib.request.Request(B + path, headers=H), timeout=30)
        body = r.read().decode()
        res[name] = {"status": r.status, "cors": r.headers.get("Access-Control-Allow-Origin"), "len": len(body), "head": body[:300]}
    except Exception as e:
        res[name] = {"error": str(e)[:300], "body": (getattr(e, "read", lambda: b"")() or b"").decode()[:300]}
os.makedirs("probe", exist_ok=True)
json.dump(res, open("probe/worker.json", "w"), indent=1)
print(json.dumps(res, indent=1)[:3000])
