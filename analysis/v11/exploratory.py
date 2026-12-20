#!/usr/bin/env python3
"""EXPLORATORY (post hoc) summaries of the V11 campaigns.  Not part of the frozen analysis: written after the
confirmatory results were seen, it only re-reads the raw rows with the frozen functions.

1. w_split.csv      withheld time W split into transient (delay + interrupted) and final-state (lost after first
                    availability + never available) parts, per campaign, scenario, arm and horizon.
2. margin_classes.csv  every E11-01 and E11-02 comparison reclassified at margin multipliers 0.25..4, using the
                    frozen compare()/classify() with the same families; fails if multiplier 1 does not reproduce the
                    frozen class of every comparison.

usage: python3 analysis/v11/exploratory.py RAW_DIR SUMMARY_DIR OUT_DIR
"""
from __future__ import annotations

import csv
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import analyze_v11 as A  # noqa: E402  (frozen; imported unchanged)


def w_split(raw: Path, out: Path) -> None:
    recs = []
    for camp in ("E11-01", "E11-01R", "E11-02", "E11-03"):
        rows = A.load(raw, camp)
        horizons = sorted({k[: -len("_W")] for k in rows[0] if k.endswith("_W") and k[0] == "h"},
                          key=lambda h: int(h[1:])) if camp == "E11-03" else ["end"]
        by = defaultdict(list)
        for r in rows:
            by[(r["scenario"], r["arm"])].append(r)
        for (sc, arm), rs in sorted(by.items()):
            for h in horizons:
                trans = [r[f"{h}_W_delay"] + r[f"{h}_W_interrupted"] for r in rs]
                final = [r[f"{h}_W_lost_after"] + r[f"{h}_W_never"] for r in rs]
                for r, t, f in zip(rs, trans, final):
                    if abs(t + f - r[f"{h}_W"]) > 1e-6:
                        raise SystemExit(f"W decomposition does not add up: {camp} {sc} {arm} {r['seed']} {h}")
                recs.append({"campaign": camp, "scenario": sc, "arm": arm, "horizon": h, "n": len(rs),
                             "W": float(np.mean([r[f"{h}_W"] for r in rs])),
                             "W_transient": float(np.mean(trans)), "W_final": float(np.mean(final))})
    A.write_csv(out / "w_split.csv", recs, drop=())


def margin_classes(raw: Path, summary: Path, out: Path) -> None:
    recs = []
    for camp in ("E11-01", "E11-02"):
        rows = A.load(raw, camp)
        by = A.index(rows)
        cells = sorted(by)
        comps = (A.comps_e1101([c for c in A.REVIEW4 if c in by]) if camp == "E11-01" else A.comps_e1102(cells))
        with open(summary / f"{camp}_comparisons.csv", newline="") as fh:
            frozen = {(r["outcome"], r["cell"], r["arm"], r["ref"]): r["class"] for r in csv.DictReader(fh)}
        for m in A.MULTIPLIERS:
            for code in A.OUT_CODES:
                for r in A.compare(by, comps, code, camp, margin_mult=m):
                    key = (code, r["cell"], r["arm"], r["ref"])
                    if m == 1.0 and frozen.get(key) != r["class"]:
                        raise SystemExit(f"multiplier 1 does not reproduce the frozen class: {camp} {key}: "
                                         f"{frozen.get(key)!r} != {r['class']!r}")
                    recs.append({"campaign": camp, "multiplier": m, "outcome": code, "cell": r["cell"],
                                 "arm": r["arm"], "ref": r["ref"], "mean_d": r["mean_d"], "margin": r["margin"],
                                 "class": r["class"]})
    A.write_csv(out / "margin_classes.csv", recs, drop=())
    print(f"margin_classes: {len(recs)} rows; multiplier 1 reproduces every frozen class")


def main():
    raw, summary, out = (Path(p) for p in sys.argv[1:4])
    out.mkdir(parents=True, exist_ok=True)
    w_split(raw, out)
    margin_classes(raw, summary, out)


if __name__ == "__main__":
    main()
