"""
Scorecard: did the gamma levels work?  Writes docs/data/score.json.

For every saved set of levels (a "window" that lasts until the next set), look at MNQ 1-minute
prices and give each level one status:
  Not touched : price never came within TOUCH pts
  Touched     : price touched it but nothing has been decided yet
  Held        : after the first touch, price moved HOLD pts away on the side it came from
                before it broke BREAK pts through the level
  Broke       : price went BREAK pts through the level first
The same test is run on random lines as a baseline, so we can see if the real levels beat luck.
All thresholds are guesses and are written here so they can be tuned.
"""
import json, os, random
from datetime import datetime

DATA = os.path.join(os.path.dirname(__file__), "..", "docs", "data")
TOUCH, HOLD, BREAK = 10, 30, 15


def base(n):
    return n.rsplit(" ", 1)[0] if n.split(" ")[-1].isdigit() else n


def classify(level, hi, lo, cl, start_price):
    """hi, lo, cl: lists of bar highs, lows, closes in time order."""
    touches, state, side = 0, None, None
    prev = start_price
    for i in range(len(hi)):
        near = lo[i] <= level + TOUCH and hi[i] >= level - TOUCH
        if state is None:
            if near:
                touches += 1
                side = "above" if prev > level else "below"
                state = "touched"
            prev = cl[i]
            if state is None:
                continue
        # decide after the touch (including the touch bar)
        if side == "above":
            held, broke = hi[i] >= level + HOLD, lo[i] <= level - BREAK
        else:
            held, broke = lo[i] <= level - HOLD, hi[i] >= level + BREAK
        if held and broke:
            continue            # both inside one bar: leave undecided
        if held:
            return "Held", touches
        if broke:
            return "Broke", touches
        prev = cl[i]
    return ("Touched" if state else "Not touched"), touches


def window_result(levels, bars, start_price):
    hi, lo, cl = list(bars["High"]), list(bars["Low"]), list(bars["Close"])
    out = []
    for l in levels:
        st, n = classify(l["mnq"], hi, lo, cl, start_price)
        out.append({"name": l["name"], "mnq": l["mnq"], "status": st, "touches": n})
    return out


def baseline(start, bars, price, seed):
    rnd = random.Random(seed)
    hi, lo, cl = list(bars["High"]), list(bars["Low"]), list(bars["Close"])
    held = broke = 0
    for _ in range(60):
        lv = price + rnd.uniform(-300, 300)
        st, _n = classify(lv, hi, lo, cl, price)
        held += st == "Held"
        broke += st == "Broke"
    return held, broke


def run(bars, now, prev=None):
    """bars: 1-minute DataFrame with ET index. Returns the score dict (and writes it)."""
    hist = json.load(open(os.path.join(DATA, "history.json")))
    for h in hist:
        h.setdefault("generated_et", h["date"] + " 16:00")
    hist.sort(key=lambda h: h["generated_et"])
    tz = bars.index.tz
    ts = lambda s: datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=tz)
    old = {w["start"]: w for w in (prev or {}).get("windows", [])}
    windows = []
    try:
        import mnq_feed
    except Exception:
        mnq_feed = None
    for k, h in enumerate(hist):
        t0 = ts(h["generated_et"])
        last = k == len(hist) - 1
        t1 = now if last else ts(hist[k + 1]["generated_et"])
        # Snapshots written during the halt or a holiday evening are not a trading window.
        if mnq_feed is not None and not mnq_feed.bar_in_session(t0):
            continue
        if h["generated_et"] in old and old[h["generated_et"]].get("closed"):
            windows.append(old[h["generated_et"]])
            continue
        seg = bars[(bars.index >= t0) & (bars.index < t1)]
        if len(seg) < 2:
            continue
        res = window_result(h["levels"], seg, h["mnq"])
        bh, bb = baseline(h["generated_et"], seg, h["mnq"], h["generated_et"])
        windows.append({"start": h["generated_et"], "end": t1.strftime("%Y-%m-%d %H:%M"), "closed": not last,
                        "levels": res, "baseline_held": bh, "baseline_broke": bb})
    # summary
    by, tot = {}, {"touched": 0, "held": 0, "broke": 0}
    bh = bb = 0
    for w in windows:
        bh += w["baseline_held"]; bb += w["baseline_broke"]
        for l in w["levels"]:
            if l["status"] == "Not touched":
                continue
            t = by.setdefault(base(l["name"]), {"touched": 0, "held": 0, "broke": 0})
            for d in (t, tot):
                d["touched"] += 1
                d["held"] += l["status"] == "Held"
                d["broke"] += l["status"] == "Broke"
    rate = lambda h, b: round(100 * h / (h + b)) if h + b else None
    for t in list(by.values()) + [tot]:
        t["hold_rate"] = rate(t["held"], t["broke"])
    out = {"updated_et": now.strftime("%Y-%m-%d %H:%M"), "thresholds": {"touch": TOUCH, "hold": HOLD, "break": BREAK},
           "windows": windows[-60:], "by_type": by, "total": tot,
           "baseline_hold_rate": rate(bh, bb), "baseline_decided": bh + bb,
           "decided": tot["held"] + tot["broke"], "first_start": windows[0]["start"] if windows else None}
    with open(os.path.join(DATA, "score.json"), "w") as f:
        json.dump(out, f, indent=1)
    return out
