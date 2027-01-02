"""Runs every 5 minutes: refreshes session notes, headlines, news and the bias page.
Does NOT download options. The levels job and the 30-minute chain trial do that.
Run:  python engine/refresh_live.py"""
import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import live, bias, econ as cal, companies

LEVELS = os.path.join(os.path.dirname(__file__), "..", "docs", "data", "levels.json")

def main():
    data = json.load(open(LEVELS))
    try:
        lv = live.run(data)
        print("Live:", len(lv["sessions"]), "blocks | headlines:", len(lv["headlines"]), "| trump:", len(lv["trump"]), "|", lv["ok"])
    except Exception as e:
        print("Live skipped:", e)
    try:
        b = bias.write(data)
        print("Bias:", b["bias"], "| news ok:", b["news"]["ok"])
    except Exception as e:
        print("Bias skipped:", e)
    extra(data)

def extra(data):
    for name, fn in (("Calendar", lambda: cal.run()), ("Companies", lambda: companies.run(data))):
        try:
            fn(); print(name, "ok")
        except Exception as e:
            print(name, "skipped:", e)

if __name__ == "__main__":
    main()
