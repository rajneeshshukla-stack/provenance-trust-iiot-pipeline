#!/usr/bin/env python3
"""Recompute the numbers in the article's abstract from the stored per-run rows and compare them with the printed values.

usage: python3 experiments/v11/principal_numbers.py OUT.json
Reads only stored rows (no simulation is run).  Exits non-zero if a printed value is not reproduced.
"""
from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

R = Path(__file__).resolve().parents[2] / "results"


def load(*parts: str) -> list:
    rows = [json.loads(x) for x in R.joinpath(*parts).read_text(encoding="utf-8").splitlines() if x.strip()]
    bad = [r for r in rows if "error" in r]
    if bad:
        raise SystemExit(f"{parts}: {len(bad)} rows with errors")
    return rows


def by_cell(rows: list) -> dict:
    out = defaultdict(dict)
    for r in rows:
        key = (r["scenario"], r["arm"] if "arm" in r else r["system"])
        if r["seed"] in out[key]:
            raise SystemExit(f"duplicate row {key} seed {r['seed']}")
        out[key][r["seed"]] = r
    return out


def main_scenarios() -> dict:
    """PBTI (main evaluation) against the corrected feed-level comparator, per scenario and seed (seeds 1-20)."""
    pbti = [r for f in ("scenarios.jsonl", "scenarios_part2.jsonl") for r in load("raw", f) if r["system"] == "PBTI"]
    b5 = load("v9", "raw", "v3_scenarios_B5c.jsonl")
    a = {(r["scenario"], r["seed"]): r for r in pbti}
    b = {(r["scenario"], r["seed"]): r for r in b5}
    scen = sorted({k[0] for k in a})
    seeds = sorted({k[1] for k in a})
    same = {}
    for col in ("nonlegit_auth", "legit_missing"):
        same[col] = sum(all(a[(s, k)][col] == b[(s, k)][col] for k in seeds) for s in scen)
    return {"scenarios": len(scen), "seeds": len(seeds), "final_forged_identical": same["nonlegit_auth"],
            "final_genuine_loss_identical": same["legit_missing"]}


def review_schedule() -> dict:
    """One-shot review on seeds 21-40: PBTI against B5 (corrected) on stolen keys (E5) and the mixed workload."""
    rows = [r for r in load("v4", "raw", "A1_review.jsonl") if r["system"] != "B5"] + load("v9", "raw",
                                                                                          "A1_review_B5c.jsonl")
    cells = by_cell(rows)
    w = lambda r: r["tm_wh_rec_s"] / max(1, r["tm_reach"])
    e5_p, e5_b = cells[("S05_stolen_key", "PBTI")], cells[("S05_stolen_key", "B5-hist")]
    mx_p, mx_b = cells[("S99_mixed", "PBTI")], cells[("S99_mixed", "B5-hist")]
    seeds = sorted(e5_p)
    extra_w = statistics.mean(w(e5_b[s]) - w(e5_p[s]) for s in seeds)
    nlx_p = statistics.mean(mx_p[s]["tm_nl_rec_s"] for s in seeds)
    nlx_b = statistics.mean(mx_b[s]["tm_nl_rec_s"] for s in seeds)
    return {"e5_extra_withheld_s": extra_w, "mixed_exposure_cut_pct": 100 * (nlx_p - nlx_b) / nlx_p,
            "mixed_exposure_cut_rec_s": nlx_p - nlx_b}


# The reported performance values are environment B's (one Amazon EC2 m7i.2xlarge instance, Amendment 08); the laptop
# measurements under results/v11/perf_disk/ are superseded (results/v11/SUPERSEDED_ENVIRONMENT_A.md).
PERF_B = ("v11", "perf_ec2", "full-20261219T035122Z", "candidate", "perf_disk", "closed.jsonl")


def throughput() -> dict:
    rows = [r for r in load(*PERF_B) if "host" not in r]
    med = {s: statistics.median(r["throughput_msg_s"] for r in rows if r["system"] == s) for s in ("PBTI", "B2")}
    return {"pbti_msg_s": med["PBTI"], "b2_msg_s": med["B2"], "ratio": med["PBTI"] / med["B2"]}


def main() -> None:
    out = {"main_scenarios": main_scenarios(), "review_schedule": review_schedule(), "closed_loop": throughput()}
    printed = [                                                          # value as printed in the revised abstract
        ("main scenarios", out["main_scenarios"]["scenarios"], 15),
        ("final forged counts identical", out["main_scenarios"]["final_forged_identical"], 15),
        ("final genuine losses identical", out["main_scenarios"]["final_genuine_loss_identical"], 14),
        ("extra withholding, stolen keys (s)", round(out["review_schedule"]["e5_extra_withheld_s"], 1), 6.4),
        ("mixed-workload exposure cut (%)", round(out["review_schedule"]["mixed_exposure_cut_pct"]), 51),
        ("PBTI / B2 closed-loop throughput", round(out["closed_loop"]["ratio"], 2), 0.19),
    ]
    failed = 0
    for name, got, want in printed:
        ok = got == want
        failed += not ok
        print(f"{'OK  ' if ok else 'FAIL'} {name}: recomputed {got}, printed {want}")
    out["all_reproduced"] = not failed
    Path(sys.argv[1]).write_text(json.dumps(out, indent=1), encoding="utf-8")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
