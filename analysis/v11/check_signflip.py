#!/usr/bin/env python3
"""Agreement of the sign-flip permutation test with the Wilcoxon decisions on comparisons with three or fewer distinct
paired differences (PROTOCOL_V11 section 7).

usage: python3 analysis/v11/check_signflip.py   (reads results/v11/summary, writes results/v11/exploratory)
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SUMMARY = ROOT / "results" / "v11" / "summary"
OUT = ROOT / "results" / "v11" / "exploratory" / "signflip_check.json"
ALPHA = 0.05


def main():
    report = json.loads((SUMMARY / "v11_analysis_report.json").read_text(encoding="utf-8"))
    rows = {}
    for f in SUMMARY.glob("*_comparisons.csv"):
        for r in csv.DictReader(open(f, encoding="utf-8")):
            rows[(r["campaign"], r["outcome"], r["cell"], r["arm"], r["ref"])] = r
    raw, holm = [], []
    for d in report["degenerate_checks"]:
        r = rows[(d["campaign"], d["outcome"], d["cell"], d["arm"], d["ref"])]
        p_w, p_s = float(r["p"]), d["signflip_p"]
        item = {k: d[k] for k in ("campaign", "outcome", "cell", "arm", "ref")} | {
            "wilcoxon_p": p_w, "p_holm": float(r["p_holm"]), "signflip_p": p_s, "class": r["class"]}
        if (p_w < ALPHA) != (p_s < ALPHA):
            raw.append(item)
        if float(r["p_holm"]) < ALPHA and not p_s < ALPHA:
            holm.append(item)
    res = {"checked": len(report["degenerate_checks"]), "raw_disagreements": raw,
           "holm_significant_not_confirmed": holm, "n_raw_disagreements": len(raw), "n_holm_not_confirmed": len(holm)}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(f"checked {res['checked']}; raw-{ALPHA} disagreements {len(raw)}; Holm-significant not confirmed {len(holm)}")


if __name__ == "__main__":
    main()
