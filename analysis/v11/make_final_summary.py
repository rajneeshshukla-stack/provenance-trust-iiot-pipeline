#!/usr/bin/env python3
"""Collect the targeted verification of the final candidate (AUD-12 + AUD-13 + AUD-14; Amendment 06) into
results/v11/correction_final/ and check every claim made about it.  Fails on any unsupported claim.  The determination
that the AUD-12 correction cannot change a campaign result (37 groups at the AUD-12-only source) stays in
results/v11/correction/ and is not repeated here.

usage: python3 analysis/v11/make_final_summary.py [RAW]   (RAW default: ../../05_Raw_Results/PC_correction_final)
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parents[1] / "05_Raw_Results" / "PC_correction_final"
OUT = ROOT / "results" / "v11" / "correction_final"
# campaign groups whose stored rows show review decisions (counters review[...] or review_decisions > 0); the other twelve
# groups make no review decision, so the changed function is never called in them (see AMENDMENT_06.md)
REVIEW_GROUPS = """attacker b5c_A0 b5c_A1 b5c_A3f b5c_A3se b5c_factorial b5c_mixed_b5 b5c_replay b5c_scen_b5 b5c_sweep v11_E11-01
v11_E11-02 v11_E11-03 v11_E11-05 v11_E11-08 v3_factorial v3_mixed_b5h v3_pbtir v3_replay v3_scen_b5h v3_sweep v4_A0 v4_A1 v4_A3f
v4_A3se""".split()
NO_REVIEW_GROUPS = """b5c_mixed_b5s b5c_scen_b5s v11_E11-01R v11_E11-09 v11_E11-10 v3_ablations v3_audit v3_mixed_b4 v3_revocation
v3_scen_b4 v3_scenarios v4_A3sc""".split()
BOUNDARY_MUTANTS = {"retry-window-boundary", "grace-boundary", "taint-boundary", "reviewer-start-boundary",
                    "reviewer-end-boundary"}


def need(cond: bool, what: str) -> None:
    if not cond:
        raise SystemExit(f"final summary: claim not supported: {what}")


def load(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def lines(pattern: str, base: Path):
    for f in base.glob(pattern):
        for x in f.read_text(encoding="utf-8").splitlines():
            yield json.loads(x)


def untimed(x):
    if isinstance(x, dict):
        return {k: untimed(v) for k, v in x.items() if "seconds" not in k}
    return [untimed(v) for v in x] if isinstance(x, list) else x


def sha_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def source_digest() -> str:                               # the digest the campaign manifests record (run_campaign.source_digest)
    h = hashlib.sha256()
    for p in sorted((ROOT / "src").rglob("*.py")):
        h.update(p.relative_to(ROOT).as_posix().encode())
        h.update(p.read_bytes())
    return h.hexdigest()


def git(*a) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, check=True).stdout.strip()


def candidate() -> dict:
    corr = load(ROOT / "research" / "CORRECTIONS.json")["src/pbti/verifier.py"]
    need(sha_file(ROOT / "src/pbti/verifier.py") == corr["corrected_sha256"], "verifier.py is not the registered corrected file")
    need(not git("status", "--porcelain", "--", "src"), "src/ has uncommitted changes")
    diff = [l.split("\t") for l in git("diff", "--numstat", "v11-candidate-aud12", "--", "src").splitlines()]
    need({d[2] for d in diff} == {"src/pbti/verifier.py", "src/pbti/v11/durable.py", "src/pbti/v11/trace_harness.py"},
         f"unexpected source changes since the AUD-12-only candidate: {diff}")
    ver = git("diff", "v11-candidate-aud12", "--", "src/pbti/verifier.py")
    added = [l for l in ver.splitlines() if l.startswith("+") and not l.startswith("+++")]
    removed = [l for l in ver.splitlines() if l.startswith("-") and not l.startswith("---")]
    need(len(added) == 2 and not removed and "info.nbf_ms" in added[0] and "INVALID_REVIEWER_CREDENTIAL" in added[1],
         "verifier.py changed beyond the two AUD-14 lines")
    return {"commit": git("rev-parse", "HEAD"), "verifier_sha256": corr["corrected_sha256"],
            "source_sha256": source_digest(), "durable_sha256": sha_file(ROOT / "src/pbti/v11/durable.py"),
            "changes_since_aud12_only_candidate": {d[2]: {"added": int(d[0]), "removed": int(d[1])} for d in diff},
            "oracle_sha256": sha_file(ROOT / "research/V11/oracle/spec_oracle_v3.py")}


def sample(digest: str) -> dict:
    base = RAW / "sample"
    out = {"groups": 0, "runs": 0, "verifier_runs": 0, "admission_calls": 0, "early_firings": 0, "review_decisions": 0,
           "decisions_outside_credential_window": 0, "credential_refusals": 0, "groups_without_decisions": []}
    for g in REVIEW_GROUPS:
        d = base / g
        need((base / f"{g}.DONE").exists(), f"sample group {g} not completed")
        cmp = load(d / "compare.json")
        need(not cmp["different"] and not cmp["missing_in_stored"] and not cmp["new_errors"]
             and cmp["matched"] == cmp["new_rows"] > 0, f"{g}: rows differ: {cmp}")
        need(load(d / "rows.manifest.json").get("source_sha256") == digest, f"{g}: ran from another source than the candidate")
        rows_text = (d / "rows.jsonl").read_text(encoding="utf-8")
        need("INVALID_REVIEWER_CREDENTIAL" not in rows_text, f"{g}: a row records the new refusal")
        out["groups"] += 1
        out["runs"] += cmp["new_rows"]
        dec = 0
        for r in lines("runs.*.jsonl", d / "counts"):
            out["verifier_runs"] += 1
            out["admission_calls"] += r["calls"]
            out["early_firings"] += r["early"]
            dec += r["reviews"]
            out["review_decisions"] += r["reviews"]
            out["decisions_outside_credential_window"] += r["review_outside_window"]
            out["credential_refusals"] += r["review_credential_refusals"]
        if not dec:
            out["groups_without_decisions"].append(g)
        need(not list(lines("review_outside.*.jsonl", d / "counts")), f"{g}: a review decision outside the credential window")
        need(not list(lines("early.*.jsonl", d / "counts")), f"{g}: an admission met a key not yet valid")
    need(out["decisions_outside_credential_window"] == 0 and out["credential_refusals"] == 0 and out["early_firings"] == 0,
         f"premise violated: {out}")
    need(out["review_decisions"] > 0, "no review decision was recorded: the instrumentation saw nothing")
    for g in NO_REVIEW_GROUPS:
        need(g not in REVIEW_GROUPS, g)
    out["groups_not_rerun"] = NO_REVIEW_GROUPS
    out["source_sha256"] = digest
    return out


def verification(digest_info: dict) -> dict:
    v = RAW / "verification"
    res: dict = {}
    tests = (v / "pytest.txt").read_text(encoding="utf-8").strip().splitlines()[-1]
    counts = {w: int(n) for n, w in re.findall(r"(\d+) (passed|skipped|failed|error)", tests)}
    need(counts.get("failed", 0) == 0 and counts.get("error", 0) == 0 and counts.get("passed", 0) > 231, f"tests: {tests}")
    res["tests"] = {"passed": counts["passed"], "skipped": counts.get("skipped", 0)}
    need("release-and-identity-identical" in (v / "deterministic.log").read_text(encoding="utf-8"), "deterministic traces")
    crash = load(v / "crash_recovery.json")["summary"]
    n_crash = crash["crashed"]
    need(n_crash > 0 and set(crash.values()) == {n_crash}, f"crash recovery {crash}")
    res["crash"] = {"cases": n_crash}
    rc = load(v / "recovery_cases.json")
    need(rc["pass"] and rc["all_recovered_exactly"] and rc["n_cases"] == 24 and len(rc["wrong_configuration_controls"]) == 2
         and rc["evaluated_implementation_log"]["result"] == "stopped", f"recovery cases: { {k: x for k, x in rc.items() if k != 'cases'} }")
    res["recovery_cases"] = {"cases": rc["n_cases"], "recovered_exactly": rc["n_cases"], "wrong_configuration_stopped": 2,
                             "evaluated_log_stopped": True}
    life, orig = load(v / "v4_locality_lifecycle_check.json"), load(ROOT / "results/v4/formal/v4_locality_lifecycle_check.json")
    parts = lambda d: untimed({k: d[k] for k in ("M", "L", "C")})
    need(life["all_pass"] and parts(life) == parts(orig), "lifecycle check differs from the original")
    impl, impl0 = load(v / "impl_check.json"), load(ROOT / "tools/proof_audit/results/impl_check.json")
    need(impl["pbti_violations"] == 0 and all(untimed(impl[k]) == untimed(impl0[k]) for k in impl if k.startswith(("R_", "X"))),
         "implementation check")
    need("identical True" in (v / "a5.log").read_text(encoding="utf-8"), "lifecycle matrix differs")
    ex, mini = load(v / "exhaustive.json"), load(v / "minimal.json")
    need(ex["P1_violations"] == 0 and ex["beyond_specification"] == 0 and mini["violations"] == [] and ex["traces"] == 2304,
         "enumeration")
    res["exhaustive"] = {"traces": ex["traces"], "violations": ex["P1_violations"], "beyond_specification": ex["beyond_specification"]}
    dif = {k: load(v / f"differential_{k}.json") for k in ("extended", "standard")}
    need(all(d["traces"] == 20000 and not d["errors"] and d["traces_with_discrepancy"] == 0 for d in dif.values()),
         f"differential: {[d['discrepancy_signatures'] for d in dif.values()]}")
    cov = dif["extended"]["coverage"]
    need(cov.get("reviewer-window-traces", 0) > 100 and cov.get("review-refused-invalid-reviewer-credential", 0) > 100,
         f"the extended generator barely exercised the reviewer window: {cov.get('reviewer-window-traces')}")
    res["differential"] = {"traces": sum(d["traces"] for d in dif.values()),
                           "traces_with_discrepancy": sum(d["traces_with_discrepancy"] for d in dif.values()),
                           "reviewer_window_traces": cov["reviewer-window-traces"],
                           "decisions_refused_for_the_credential_window": cov["review-refused-invalid-reviewer-credential"]}
    std, ext = load(v / "mutation.json"), load(v / "mutation_extended.json")
    ids = {r["id"]: r for r in ext["results"]}
    need(ext["mutants"] == 38 and ids["aud12-reintroduced"]["traces_detecting"] > 0, "mutation: the reintroduced AUD-12 defect")
    for m in ("reviewer-window-unchecked", "reviewer-start-ignored", "reviewer-end-ignored"):
        need(ids[m]["traces_detecting"] > 0, f"mutation: {m} survives the extended comparison")
    left = {r["id"] for r in ext["results"] if not r["traces_detecting"]}
    need(left <= BOUNDARY_MUTANTS, f"mutation: survivors that are not boundary mutants: {sorted(left - BOUNDARY_MUTANTS)}")
    res["mutation"] = {"mutants": ext["mutants"], "killed_standard": std["killed"], "killed_extended": ext["killed"],
                       "survivors_standard": [r["id"] for r in std["results"] if not r["traces_detecting"]],
                       "survivors_extended": sorted(left),
                       "reviewer_mutants_killed_by_comparison": sorted(m for m in ids if m.startswith("reviewer") and ids[m]["traces_detecting"])}
    ref = load(v / "b5c_refmodel" / "compare.json")
    need(ref["stored_rows"] == ref["new_rows"] == 14280 and not (ref["missing"] or ref["extra"] or ref["different"]),
         f"comparator reference model: {ref}")
    res["refmodel_b5"] = {"comparisons": ref["new_rows"], "rows_differing": ref["different"]}
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ("release_traces.json", "identity_controls.json", "crash_recovery.json", "recovery_cases.json",
                 "v4_locality_lifecycle_check.json", "impl_check.json", "a5_lifecycle_matrix.txt", "exhaustive.json",
                 "minimal.json", "differential_extended.json", "differential_standard.json", "mutation.json",
                 "mutation_extended.json", "pytest.txt"):
        if (v / name).exists():
            shutil.copy2(v / name, OUT / name)
    shutil.copy2(v / "b5c_refmodel" / "compare.json", OUT / "b5c_refmodel.compare.json")
    return res


def main() -> None:
    cand = candidate()
    res = {"candidate": cand, "sample_review_groups": sample(cand["source_sha256"]), **verification(cand)}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "sample").mkdir(exist_ok=True)
    for g in REVIEW_GROUPS:
        shutil.copy2(RAW / "sample" / g / "compare.json", OUT / "sample" / f"{g}.compare.json")
    (OUT / "summary.json").write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
