#!/usr/bin/env python3
"""Collect the determination and re-verification of the candidate implementation (Amendment 05) into
results/v11/correction/ and check every claim made about them.  Fails on any unsupported claim.

usage: python3 analysis/v11/make_correction_summary.py [RAW]   (RAW default: ../../05_Raw_Results/PC_correction)
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parents[1] / "05_Raw_Results" / "PC_correction"
OUT = ROOT / "results" / "v11" / "correction"
GROUPS = """v11_E11-01 v11_E11-01R v11_E11-02 v11_E11-03 v11_E11-05 v11_E11-08 v11_E11-09 v11_E11-10 v4_A0 v4_A1
v4_A3f v4_A3sc v4_A3se b5c_A0 b5c_A1 b5c_A3f b5c_A3se attacker v3_scenarios v3_scen_b4 v3_pbtir v3_revocation
v3_ablations v3_audit v3_sweep v3_factorial v3_replay b5c_scen_b5 b5c_scen_b5s b5c_mixed_b5 b5c_mixed_b5s b5c_sweep
b5c_factorial b5c_replay v3_scen_b5h v3_mixed_b5h v3_mixed_b4""".split()


def need(cond: bool, what: str) -> None:
    if not cond:
        raise SystemExit(f"correction summary: claim not supported: {what}")


def load(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def lines(pattern: str, base: Path):
    for f in base.glob(pattern):
        for x in f.read_text(encoding="utf-8").splitlines():
            yield json.loads(x)


def untimed(x):
    """The value without wall-clock fields, for exact comparison with an original result."""
    if isinstance(x, dict):
        return {k: untimed(v) for k, v in x.items() if "seconds" not in k}
    return [untimed(v) for v in x] if isinstance(x, list) else x


def stored_scan() -> dict:
    """Every stored result row's receipt counts, by disposition and reason (pilot, superseded and re-executed rows included;
    it cannot see an early key that the evaluated code refused first as revoked or expired: the instrumented sample does)."""
    rows = with_rx = receipts = early = 0
    for f in sorted((ROOT / "results").rglob("*.jsonl")):
        rel = f.relative_to(ROOT / "results").as_posix()
        if any(x in rel for x in ("containers", "aud12", "host_evidence", "perf_", "correction")):
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if not isinstance(r, dict):
                continue
            rows += 1
            rx = [k for k in r if k.startswith("rx[")]
            with_rx += bool(rx)
            receipts += sum(r[k] for k in rx)
            early += sum(r[k] for k in rx if "KEY_NOT_YET_VALID" in k)
    need(early == 0, f"{early} stored receipts refused as not yet valid")
    return {"rows": rows, "rows_with_receipts": with_rx, "receipts": receipts, "early_receipts": early}


def sample() -> dict:
    base = RAW / "sample"
    out = {"groups": 0, "runs": 0, "verifier_runs": 0, "admission_calls": 0, "early_firings": 0,
           "midrun_issuances": 0, "future_issuances": 0}
    digests, fields_added = set(), set()
    for g in GROUPS:
        d = base / g
        need((base / f"{g}.DONE").exists(), f"sample group {g} not completed")
        cmp = load(d / "compare.json")
        need(not cmp["different"] and not cmp["missing_in_stored"] and not cmp["new_errors"]
             and cmp["matched"] == cmp["new_rows"] > 0, f"{g}: rows differ: {cmp}")   # exact one-to-one matching
        man = d / "rows.manifest.json"
        if man.exists():
            digests.add(load(man).get("source_sha256"))
        fields_added |= set(cmp.get("fields_only_in_new", []))
        out["groups"] += 1
        out["runs"] += cmp["new_rows"]
        for r in lines("runs.*.jsonl", d / "counts"):
            out["verifier_runs"] += 1
            out["admission_calls"] += r["calls"]
            out["early_firings"] += r["early"]
        early_log = list(lines("early.*.jsonl", d / "counts"))
        need(not early_log, f"{g}: the new test fired: {early_log[:3]}")
        for r in lines("issues.*.jsonl", d / "counts"):
            out["midrun_issuances"] += r["now_ms"] > 0
            out["future_issuances"] += r["future"]
    need(out["early_firings"] == 0 and out["future_issuances"] == 0, f"premise violated: {out}")
    need(out["verifier_runs"] > 0 and out["admission_calls"] > 0, "the instrumentation recorded nothing")
    need(len(digests - {None}) == 1, f"sample groups ran from different sources: {digests}")
    out["source_sha256"] = (digests - {None}).pop()
    out["fields_not_in_stored_rows"] = sorted(fields_added)
    return out


def verification() -> dict:
    v = RAW / "verification"
    tests = (v / "pytest.txt").read_text(encoding="utf-8").strip().splitlines()[-1]
    counts = {w: int(n) for n, w in re.findall(r"(\d+) (passed|skipped|failed|error)", tests)}
    need(counts.get("failed", 0) == 0 and counts.get("error", 0) == 0 and counts.get("passed", 0) > 0, f"tests: {tests}")
    need("release-and-identity-identical" in (v / "deterministic.log").read_text(encoding="utf-8"), "deterministic traces")
    crash = load(v / "crash_recovery.json")["summary"]
    n_crash = crash["crashed"]
    need(n_crash > 0 and set(crash.values()) == {n_crash}, f"crash recovery {crash}")
    life, orig = load(v / "v4_locality_lifecycle_check.json"), load(ROOT / "results/v4/formal/v4_locality_lifecycle_check.json")
    parts = lambda d: untimed({k: d[k] for k in ("M", "L", "C")})
    need(life["all_pass"] and parts(life) == parts(orig), "lifecycle check differs from the original")
    impl, impl0 = load(v / "impl_check.json"), load(ROOT / "tools/proof_audit/results/impl_check.json")
    need(impl["pbti_violations"] == 0, "implementation check")
    need(all(untimed(impl[k]) == untimed(impl0[k]) for k in impl if k.startswith(("R_", "X"))),
         "implementation check differs from the original")
    rl = (v / "rule_l_bounded_check.log").read_text(encoding="utf-8")
    m = re.findall(r'"total_violations": (\d+)', rl)
    need(m and m[-1] == "0", f"Rule L bounded check: {m}")
    need("identical True" in (v / "a5.log").read_text(encoding="utf-8"), "lifecycle matrix differs")
    ex, mini = load(v / "exhaustive.json"), load(v / "minimal.json")
    need(ex["P1_violations"] == 0 and ex["beyond_specification"] == 0 and mini["violations"] == [], "enumeration")
    diffs = [load(v / f"differential_{k}.json") for k in ("extended", "standard")]
    need(all(not d["errors"] and d["traces_with_discrepancy"] == 0 for d in diffs),
         f"differential: {[d['discrepancy_signatures'] for d in diffs]}")
    std, ext = load(v / "mutation.json"), load(v / "mutation_extended.json")
    ext_by_id = {r["id"]: r for r in ext["results"]}
    need(ext_by_id["aud12-reintroduced"]["traces_detecting"] > 0, "the reintroduced defect is not detected")
    left = {r["id"] for r in ext["results"] if not r["traces_detecting"]}
    # the documents say the survivors are boundary conditions with targeted tests (tests/v11/test_boundaries.py)
    need(left == {"retry-window-boundary", "grace-boundary", "taint-boundary"}, f"extended survivors {sorted(left)}")
    ref = load(v / "b5c_refmodel" / "compare.json")
    need(ref["stored_rows"] == ref["new_rows"] == 14280 and not (ref["missing"] or ref["extra"] or ref["different"]),
         f"reference model of the comparator: {ref}")
    shutil.copy2(v / "b5c_refmodel" / "compare.json", OUT / "b5c_refmodel.compare.json")
    for name in ("release_traces.json", "identity_controls.json", "crash_recovery.json", "v4_locality_lifecycle_check.json",
                 "impl_check.json", "a5_lifecycle_matrix.txt", "exhaustive.json", "minimal.json",
                 "differential_extended.json", "differential_standard.json", "mutation.json", "mutation_extended.json",
                 "pytest.txt"):
        src = v / name
        if src.exists():
            shutil.copy2(src, OUT / name)
    return {"tests": {"passed": counts.get("passed", 0), "skipped": counts.get("skipped", 0)},
            "crash": {"cases": n_crash},
            "differential": {"traces": sum(d["traces"] for d in diffs),
                             "traces_with_discrepancy": sum(d["traces_with_discrepancy"] for d in diffs)},
            "mutation": {"mutants": ext["mutants"], "killed_standard": std["killed"], "killed_extended": ext["killed"],
                         "survivors_standard": [r["id"] for r in std["results"] if not r["traces_detecting"]],
                         "survivors_extended": [r["id"] for r in ext["results"] if not r["traces_detecting"]]},
            "exhaustive": {"traces": ex["traces"], "violations": ex["P1_violations"],
                           "beyond_specification": ex["beyond_specification"]},
            "refmodel_b5": {"comparisons": ref["new_rows"], "rows_differing": ref["different"]}}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    res = {"stored_scan": stored_scan(), "sample": sample(), **verification()}
    for g in GROUPS:
        (OUT / "sample").mkdir(exist_ok=True)
        shutil.copy2(RAW / "sample" / g / "compare.json", OUT / "sample" / f"{g}.compare.json")
    (OUT / "summary.json").write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
