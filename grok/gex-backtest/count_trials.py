"""Count every candidate formula evaluated in the saved sweep files (unique configs)."""
import argparse, json, os, hashlib, glob

ap = argparse.ArgumentParser()
ap.add_argument("--sweep-dir", default=os.environ.get("SWEEP_DIR"))
ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "trial_inventory.json"))
args = ap.parse_args()
if not args.sweep_dir:
    raise SystemExit("pass --sweep-dir <folder with the saved sweep JSON files>")
D = args.sweep_dir

def canon(cfg):
    return json.dumps(cfg, sort_keys=True, default=str)

records = []  # (stage, name, cfg or None, saw_2025)

def add(stage, name, cfg, saw2025):
    records.append({"stage": stage, "name": name, "cfg": canon(cfg) if cfg is not None else None, "saw_2025": saw2025})

def walk_cfg(stage, obj, saw2025, prefix=""):
    if isinstance(obj, dict):
        if "config" in obj and isinstance(obj["config"], dict):
            add(stage, prefix, obj["config"], saw2025)
            return
        for k, v in obj.items():
            walk_cfg(stage, v, saw2025, prefix + "/" + k)

# Stage 0: 2025-only study (H1 2025 in-sample, H2 2025 test)
for f, st in [("r1_r2.json", "S0 r1_r2 (2025 H1)"), ("r3.json", "S0 r3 (2025 H1)"), ("r4.json", "S0 r4 (2025 H1)")]:
    j = json.load(open(os.path.join(D, f)))
    def names(o, p=""):
        if isinstance(o, dict):
            if "walls" in o:
                add(st, p, None, True); return
            for k, v in o.items():
                names(v, p + "/" + k)
    names(j)
j = json.load(open(os.path.join(D, "results.json")))
for k, c in j["configs"].items():
    add("S0 r5 finalists (2025 H1/H2)", k, c, True)

# Stage 1: 3-year MNQ rounds, IS 2023-2024
j = json.load(open(os.path.join(D, "mnq_r1_r4.json")))
def names(o, p="", st=""):
    if isinstance(o, dict):
        if "walls" in o:
            add(st, p, None, False); return
        for k, v in o.items():
            names(v, p + "/" + k, st)
for rnd in ["round1", "round2", "round3", "round4"]:
    names(j[rnd], "", "S1 mnq " + rnd + " (IS 2023-24)")
j = json.load(open(os.path.join(D, "mnq_3yr_results.json")))
for rnd in ["round1_is", "round2_is", "round3_is", "round4_is"]:
    names(j[rnd], "", "S1 mnq " + rnd + " (IS 2023-24)")
names(j["round5_validation"]["touch10"]["OOS_2025"], "", "S1 mnq round5 OOS duel (incl 2025)")

# Stage 2
j = json.load(open(os.path.join(D, "wave2_is_results.json")))
for w, d in j.items():
    for k, v in d.items():
        add("S2 " + w + " (IS 2023-24)", k, v.get("config"), False)
j = json.load(open(os.path.join(D, "wave2_combo_is.json")))
for k, v in j.items():
    add("S2 combo (IS 2023-24)", k, v.get("config"), False)
add("S2d OOS duel (incl 2025)", "Formula_A2b", None, True)

# Stage 3
j = json.load(open(os.path.join(D, "wave3_is_screen.json")))
def names3(o, p=""):
    if isinstance(o, dict):
        if "is" in o or "touch25" in o or "walls" in o:
            add("S3 screen (IS 2023-24)", p, o.get("config") if isinstance(o.get("config"), dict) else None, False); return
        for k, v in o.items():
            names3(v, p + "/" + k)
names3(j)
j = json.load(open(os.path.join(D, "wave3_combo_is.json")))
def names3c(o, p=""):
    if isinstance(o, dict):
        if "touch25" in o or "is" in o or "walls" in o:
            add("S3 combo (IS 2023-24)", p, o.get("config") if isinstance(o.get("config"), dict) else None, False); return
        for k, v in o.items():
            names3c(v, p + "/" + k)
names3c(j)
j = json.load(open(os.path.join(D, "wave3_duel_results.json")))
for k, c in j["configs"].items():
    add("S3 OOS duel (incl 2025)", k, c, True)

# phase1 baselines 7yr
j = json.load(open(os.path.join(D, "phase1_baselines.json")))
for k in j["models"]:
    add("7yr phase1 baselines (incl 2025)", k, None, True)

# Stage 4
j = json.load(open(os.path.join(D, "wave4a_screen.json")))
for k, v in j.items():
    add("S4a screen (2019-24)", k, v.get("cfg") if isinstance(v, dict) else None, False)
j = json.load(open(os.path.join(D, "wave4b_combos.json")))
for k, v in j.items():
    add("S4b combos (2019-24)", k, v.get("cfg") if isinstance(v, dict) else None, False)
j = json.load(open(os.path.join(D, "wave4_oos_duel.json")))
for k, v in j.items():
    add("S4 OOS duel (incl 2025)", k, v.get("cfg"), True)
j = json.load(open(os.path.join(D, "wave5_oos_duel.json")))
for k, v in j.items():
    add("S5 OOS duel (incl 2025)", k, v.get("cfg"), True)
j = json.load(open(os.path.join(D, "wave6_oos_duel.json")))
for k, v in j.items():
    add("S6 OOS duel (incl 2025)", k, v.get("cfg"), True)

# wave5a / wave6a screens: configs defined in scripts; count names from scripts
import re
for scr, st in [("run_wave5a_screen.py", "S5a screen (2019-24)"), ("run_wave6a_screen.py", "S6a screen (2019-24)")]:
    src = open(os.path.join(D, scr)).read()
    # find dict literal entries "name": cfg
    m = re.findall(r'^\s{4}"([A-Za-z0-9_.+\-]+)":\s', src, flags=re.M)
    for k in m:
        add(st, k, None, False)
    print(st, "names from script:", len(m), m)

from collections import Counter, defaultdict
by_stage = defaultdict(list)
for r in records:
    by_stage[r["stage"]].append(r["name"])
for st, ns in by_stage.items():
    print(f"{st}: {len(ns)}  {ns[:6]}")
print("TOTAL evaluations (incl. repeats/benchmarks):", len(records))
uniq_names = set((r["stage"].split()[0], r["name"].split("/")[-1]) for r in records)
print("unique (stage-family, name):", len(uniq_names))
cfgs = set(r["cfg"] for r in records if r["cfg"])
print("unique config dicts captured:", len(cfgs), " records with cfg:", sum(1 for r in records if r["cfg"]))
json.dump(records, open(args.out, "w"), indent=1)
