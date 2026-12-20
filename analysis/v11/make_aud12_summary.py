#!/usr/bin/env python3
"""Collect the AUD-12 validation outputs (05_Raw_Results/PA_aud12) into results/v11/aud12/ and check every claim made
about them.  usage: python3 analysis/v11/make_aud12_summary.py
"""
from __future__ import annotations

import itertools
import json
import re
import shutil
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT.parents[1] / "05_Raw_Results" / "PA_aud12"
OUT = ROOT / "results" / "v11" / "aud12"
COPY = ("minimal_evaluated.json", "minimal_corrected.json", "exhaustive_evaluated.json", "exhaustive_corrected.json",
        "property_evaluated.json", "property_corrected.json",
        "differential_corrected_extended.json", "differential_corrected_standard.json")


def load(name: str) -> dict:
    return json.loads((RAW / name).read_text(encoding="utf-8"))


def need(cond: bool, what: str) -> None:
    if not cond:
        raise SystemExit(f"AUD-12 validation: claim not supported: {what}")


def main() -> None:
    mev, mco = load("minimal_evaluated.json"), load("minimal_corrected.json")
    need(mev["violations"] == ["A", "B", "C"], f"evaluated violations {mev['violations']}")
    need(mco["violations"] == [], "corrected code still grants authority in a minimal case")
    need(mev["cases"]["D"]["authoritative"] and mco["cases"]["D"]["authoritative"], "legitimate release changed")
    pev, pco = load("property_evaluated.json"), load("property_corrected.json")
    need(pco["traces_violating_property"] == 0, "property violated on corrected code")
    need(pco["traces_with_authority_the_oracle_does_not_grant"] == 0, "corrected code grants extra authority")
    # the random generator does not reach the release path: its result for the evaluated code is recorded, not claimed
    xev, xco = load("exhaustive_evaluated.json"), load("exhaustive_corrected.json")
    need(xev["factors"] == xco["factors"] and xev["traces"] == xco["traces"], "enumerations differ")
    need(xco["P1_violations"] == 0 and xco["beyond_specification"] == 0, "corrected code violates in the enumeration")
    risky = {f"revoked={r} early={e}" for r in ("origin", "relay", "both") for e in ("origin", "relay", "both")}
    violating = {k for k, g in xev["by_keys"].items() if g["P1_violations"]}
    need(violating == risky, f"violating key combinations {sorted(violating)}")
    keys = list(xev["factors"])
    for values, a, b in zip(itertools.product(*xev["factors"].values()), xev["records"], xco["records"]):
        f = dict(zip(keys, values))
        early_receipt = f["early"] != "none" and f["receipt"] < 10_000
        need(early_receipt or a[:3] == b[:3], f"versions differ although no key was early at receipt: {f}")
        need(a[2] - b[2] == a[3], f"authority differs other than by the violations: {f}")
    diffs = {k: load(f"differential_corrected_{k}.json") for k in ("extended", "standard")}
    for k, d in diffs.items():
        need(not d.get("errors"), f"differential {k} errors")
        # every per-statement mismatch must be one where the corrected code rejects and the oracle does not
        lenient = [s for s in d["discrepancy_signatures"] if s != "reviews" and not s.startswith("disposition REJECT(")]
        need(not lenient, f"differential {k}: mismatches in the lenient direction {lenient}")
    tests = (RAW / "pytest_full.txt").read_text(encoding="utf-8").strip().splitlines()[-1]
    counts = {w: int(n) for n, w in re.findall(r"(\d+) (passed|skipped|failed|error)", tests)}
    need(counts.get("failed", 0) == 0 and counts.get("error", 0) == 0, f"tests: {tests}")
    eq = (RAW / "equivalence.log").read_text(encoding="utf-8")
    rows = [(int(a), int(b), int(c)) for a, b, c in re.findall(r"compared (\d+) rows, different (\d+), missing in stored (\d+)", eq)]
    need(len(rows) == 8 and all(b == 0 and c == 0 for _, b, c in rows), f"equivalence: {rows}")
    det = (RAW / "deterministic.log").read_text(encoding="utf-8")
    need("release-and-identity-identical" in det, "release or identity outputs differ")
    crash = load("crash_recovery.json")
    n_crash = crash["summary"]["crashed"]
    need(n_crash > 0 and set(crash["summary"].values()) == {n_crash}, f"crash recovery {crash['summary']}")
    perf = [json.loads(x) for x in (RAW / "perf.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    by = {v: {r["rep"]: r["throughput_msg_s"] for r in perf if r["variant"] == v} for v in ("evaluated", "corrected")}
    need(len(by["evaluated"]) == len(by["corrected"]) == 7, "performance pairs incomplete")
    ratios = [by["corrected"][k] / by["evaluated"][k] for k in sorted(by["evaluated"])]
    OUT.mkdir(parents=True, exist_ok=True)
    for name in COPY:
        shutil.copy2(RAW / name, OUT / name)
    summary = {"tests_passed": counts.get("passed", 0), "tests_skipped": counts.get("skipped", 0),
               "equivalence_rows": sum(a for a, _, _ in rows), "equivalence_different": 0,
               "crash_cases": n_crash,
               "exhaustive_traces": xev["traces"], "exhaustive_violations": xev["P1_violations"],
               "exhaustive_combinations": len(violating), "exhaustive_beyond_specification": xev["beyond_specification"],
               "exhaustive_shared_with_specification": xev["P1_violations"] - xev["beyond_specification"],
               "exhaustive_authoritative_evaluated": xev["authoritative"],
               "exhaustive_authoritative_corrected": xco["authoritative"],
               "random_property_violations_evaluated": pev["traces_violating_property"],
               "differential_mismatch_traces": {k: d["traces_with_discrepancy"] for k, d in diffs.items()},
               "perf_evaluated_msg_s": statistics.median(by["evaluated"].values()),
               "perf_corrected_msg_s": statistics.median(by["corrected"].values()),
               "perf_ratio_median": statistics.median(ratios), "perf_ratio_min": min(ratios),
               "perf_ratio_max": max(ratios), "perf_change_pct": 100 * (statistics.median(ratios) - 1)}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    sys.exit(main())
