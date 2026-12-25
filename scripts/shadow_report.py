#!/usr/bin/env python3
"""On-demand running report for the 60-day Formula A5 shadow test.

Reads docs/data/shadow/score_log.jsonl and prints a table to stdout.
Does not update any webpage. Run:

    python3 scripts/shadow_report.py
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DEFAULT_LOG = os.path.join(ROOT, "docs", "data", "shadow", "score_log.jsonl")
TARGET_DAYS = 60
PERM_N = 5000
PERM_SEED = 12345
MIN_DAYS_FOR_P = 5


def load_log(path):
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def scored_days(rows):
    scores = [r for r in rows if r.get("type") == "score" and r.get("counts_toward_60")]
    scores.sort(key=lambda r: r.get("snapshot_date") or "")
    return scores[:TARGET_DAYS]


def _rate(held, n):
    if not n:
        return None
    return held / n


def pooled(scores, key):
    n = held = 0
    per_day = []
    for rec in scores:
        block = rec.get(key) or {}
        dn = int(block.get("n") or 0)
        dh = int(block.get("held") or 0)
        n += dn
        held += dh
        per_day.append((dh, dn))
    return {"n": n, "held": held, "rate": _rate(held, n), "per_day": per_day}


def paired_signflip_pvalue(live_days, a5_days, n_perm=PERM_N, seed=PERM_SEED):
    """Paired day sign-flip permutation on the pooled All-Walls hold-rate gap.

    Matches grok/gex-backtest/verify_a5.py: swap Live/A5 labels within each day,
    statistic = pooled A5 rate minus pooled Live rate. Two-sided.
    """
    if len(live_days) != len(a5_days) or not live_days:
        return None
    h_l = [d[0] for d in live_days]
    n_l = [d[1] for d in live_days]
    h_a = [d[0] for d in a5_days]
    n_a = [d[1] for d in a5_days]

    def stat(hl, nl, ha, na):
        sl, sa = sum(nl), sum(na)
        rl = (sum(hl) / sl) if sl else 0.0
        ra = (sum(ha) / sa) if sa else 0.0
        return ra - rl

    obs = stat(h_l, n_l, h_a, n_a)
    rng = random.Random(seed)
    cnt = 0
    n = len(live_days)
    for _ in range(n_perm):
        hl, nl, ha, na = [], [], [], []
        for i in range(n):
            if rng.random() < 0.5:
                hl.append(h_a[i]); nl.append(n_a[i]); ha.append(h_l[i]); na.append(n_l[i])
            else:
                hl.append(h_l[i]); nl.append(n_l[i]); ha.append(h_a[i]); na.append(n_a[i])
        if abs(stat(hl, nl, ha, na)) >= abs(obs) - 1e-12:
            cnt += 1
    return (cnt + 1) / (n_perm + 1)


def sha_check(rows):
    shas = []
    for rec in rows:
        if rec.get("type") == "snapshot" and rec.get("run_type") == "5pm" and rec.get("eligible_for_scoring"):
            sha = rec.get("a5_code_sha")
            if sha:
                shas.append(sha)
        if rec.get("type") == "score" and rec.get("a5_code_sha"):
            shas.append(rec.get("a5_code_sha"))
    uniq = []
    for s in shas:
        if s not in uniq:
            uniq.append(s)
    changed = len(uniq) > 1
    return {"shas": uniq, "changed": changed, "first": uniq[0] if uniq else None}


def fmt_pct(rate):
    if rate is None or (isinstance(rate, float) and math.isnan(rate)):
        return "n/a"
    return f"{100.0 * rate:.1f}%"


def fmt_gap(a, b):
    if a is None or b is None:
        return "n/a"
    return f"{100.0 * (a - b):+.2f} pp"


def build_report(rows):
    scores = scored_days(rows)
    live25 = pooled(scores, "live_25")
    a525 = pooled(scores, "a5_25")
    live10 = pooled(scores, "live_10")
    a510 = pooled(scores, "a5_10")
    p25 = None
    if len(scores) >= MIN_DAYS_FOR_P:
        p25 = paired_signflip_pvalue(live25["per_day"], a525["per_day"])
    sha = sha_check(rows)
    gap25 = None if live25["rate"] is None or a525["rate"] is None else a525["rate"] - live25["rate"]
    gap10 = None if live10["rate"] is None or a510["rate"] is None else a510["rate"] - live10["rate"]
    passed = None
    if len(scores) >= TARGET_DAYS and p25 is not None and gap25 is not None and gap10 is not None:
        passed = bool(gap25 > 0 and p25 < 0.05 and gap10 > 0)
    return {
        "days_scored": len(scores),
        "target_days": TARGET_DAYS,
        "live_25": live25,
        "a5_25": a525,
        "live_10": live10,
        "a5_10": a510,
        "gap_25": gap25,
        "gap_10": gap10,
        "p_signflip_25": p25,
        "sha": sha,
        "passed": passed,
        "skips": sum(1 for r in rows if r.get("type") == "skip"),
        "snapshots": sum(1 for r in rows if r.get("type") == "snapshot"),
    }


def print_report(rep):
    print("Formula A5 shadow test — running report")
    print(f"Days scored: {rep['days_scored']} / {rep['target_days']}")
    print(f"Snapshots logged: {rep['snapshots']}   skipped (holiday/roll/weekend): {rep['skips']}")
    print()
    print(f"{'Score':<16}{'Live':>10}{'A5':>10}{'Gap A5-Live':>14}{'Live n':>10}{'A5 n':>8}")
    print(
        f"{'All Walls 25-pt':<16}{fmt_pct(rep['live_25']['rate']):>10}{fmt_pct(rep['a5_25']['rate']):>10}"
        f"{fmt_gap(rep['a5_25']['rate'], rep['live_25']['rate']):>14}"
        f"{rep['live_25']['n']:>10}{rep['a5_25']['n']:>8}"
    )
    print(
        f"{'All Walls 10-pt':<16}{fmt_pct(rep['live_10']['rate']):>10}{fmt_pct(rep['a5_10']['rate']):>10}"
        f"{fmt_gap(rep['a5_10']['rate'], rep['live_10']['rate']):>14}"
        f"{rep['live_10']['n']:>10}{rep['a5_10']['n']:>8}"
    )
    print()
    if rep["p_signflip_25"] is None:
        print(f"Paired day sign-flip p-value (25-pt): n/a (need at least {MIN_DAYS_FOR_P} scored days)")
    else:
        print(f"Paired day sign-flip p-value (25-pt): {rep['p_signflip_25']:.4f}")
    sha = rep["sha"]
    if sha["changed"]:
        print("FORMULA SHA CHANGED MID-TEST:", ", ".join(sha["shas"]))
    elif sha["first"]:
        print("A5 formula commit SHA:", sha["first"], "(unchanged)")
    else:
        print("A5 formula commit SHA: n/a")
    print()
    if rep["days_scored"] < TARGET_DAYS:
        print("Pass rule is evaluated only after 60 scored trading days. No mid-test decision.")
    elif rep["passed"]:
        print("PASS: A5 beats Live on 25-pt walls (p < 0.05) and the 10-pt gap is positive.")
        print("Propose the live change to Keyaan. Live stays unchanged until Keyaan approves.")
    else:
        print("DOES NOT PASS: A5 stays out. Live remains unchanged.")


def main(argv=None):
    ap = argparse.ArgumentParser(description="On-demand A5 shadow test report")
    ap.add_argument("--log", default=DEFAULT_LOG)
    ap.add_argument("--json", action="store_true", help="print JSON instead of the table")
    args = ap.parse_args(argv)
    rows = load_log(args.log)
    rep = build_report(rows)
    if args.json:
        slim = dict(rep)
        for k in ("live_25", "a5_25", "live_10", "a5_10"):
            slim[k] = {kk: vv for kk, vv in rep[k].items() if kk != "per_day"}
        json.dump(slim, sys.stdout, indent=1)
        sys.stdout.write("\n")
    else:
        print_report(rep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
