#!/usr/bin/env python3
"""E11-12: deterministic crash-recovery tests at transaction boundaries (Reviewer 2 point 20).

A receipt stream is recorded from a virtual-time run.  A child process feeds it to a durable PBTI verifier with group
commit every G receipts and is killed (os._exit) at an injected point: during a transaction, just before COMMIT, just
after COMMIT, or between commits.  The parent recovers from the database and checks, against uncrashed in-memory
runs, that (1) the durable evidence log is an exact prefix of the reference log, (2) registry and authoritative state
equal those of the reference after the same number of receipts, (3) every evidence record's input is present, the
auditor passes, and (4) redelivering every unacknowledged receipt reaches the reference final state.  The historical
store (blobs only) is crashed the same way for comparison.

usage: python3 experiments/v11/crash_recovery.py --out results/v11/E11-12_crash_recovery.json
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import env_preflight                                    # noqa: E402  (AMENDMENT_01)

from pbti.audit import audit_pbti                       # noqa: E402
from pbti.scenarios import build                        # noqa: E402
from pbti.store import SQLiteStore                      # noqa: E402
from pbti.v11.durable import DurableStore, make_durable_pbti, recover  # noqa: E402
from pbti.verifier import PBTIVerifier                  # noqa: E402

G = 50


def record_stream(seed: int, scenario: str = "S99_mixed"):
    w = build(scenario, "PBTI", seed, temporal=False, duration_ms=200_000, drain_ms=60_000)
    stream = []
    ingest = w.sys.ingest

    def tap(wire, t, meta=None, *a, **kw):
        stream.append((t, wire, {"tid": (meta or {}).get("tid")}))
        return ingest(wire, t, meta, *a, **kw)
    w.sys.ingest = tap
    w.run()
    return w, stream


def fresh(w):
    return PBTIVerifier(w.trust, w.policy, w.vkeys, cfg=w.cfg.vcfg)


def state(v):
    reg = {k: (s.state(), s.tainted, tuple(sorted(s.versions))) for k, s in v.reg.slots.items()}
    auth = sorted(repr((k, ck)) for k, ck in v.authoritative())
    return reg, auth


def reference(w, stream, n):
    v = fresh(w)
    for t, wire, meta in stream[:n]:
        v.ingest(wire, t, meta)
    return v


def child(w, stream, path, stage, k, durable: bool):
    if durable:
        v, store = make_durable_pbti(w.trust, w.policy, w.vkeys, path, cfg=w.cfg.vcfg)
    else:
        store = SQLiteStore(path)
        v = PBTIVerifier(w.trust, w.policy, w.vkeys, store=store, cfg=w.cfg.vcfg)

    def fault(at, commit_no):
        if at == stage and commit_no == k:
            os._exit(77)
    if durable:
        store.fault = fault
    for i, (t, wire, meta) in enumerate(stream):
        v.ingest(wire, t, meta)
        if stage == "between_commits" and i == k * G + G // 2:
            os._exit(77)
        if (i + 1) % G == 0:
            store.flush()
            if not durable and stage != "between_commits" and (i + 1) // G - 1 == k:
                os._exit(77)
    store.flush()
    os._exit(0)


def one_case(w, stream, ref_final, stage, k, tmp):
    path = os.path.join(tmp, f"{stage}-{k}.db")
    p = mp.get_context("fork").Process(target=child, args=(w, stream, path, stage, k, True))
    p.start(); p.join()
    crashed = p.exitcode == 77
    v, store = recover(path, w.trust, w.policy, w.vkeys, cfg=w.cfg.vcfg)
    n = len(v.evidence.records)
    res = {"stage": stage, "commit": k, "crashed": crashed, "receipts_durable": n}
    ref_n = reference(w, stream, n)
    res["evidence_is_reference_prefix"] = v.evidence.records == ref_final.evidence.records[:n]
    res["state_matches_reference_prefix"] = state(v) == state(ref_n)
    res["committed_multiple_of_group"] = n % G == 0 or n == len(stream)
    # audit a second recovery after the start-up tick (window emission and checkpoint) at the last durable time
    va, sa = recover(path, w.trust, w.policy, w.vkeys, cfg=w.cfg.vcfg)
    if va.evidence.records:
        va.finalize(json.loads(va.evidence.records[-1])["t"])
    a = audit_pbti(v_attach_store(va, sa), replay=True)
    res["audit_pass"], res["audit_findings"] = a["pass"], a["findings"]
    # redeliver everything not acknowledged (acknowledgement follows commit)
    for t, wire, meta in stream[n:]:
        v.ingest(wire, t, meta)
    v.finalize(stream[-1][0])
    ref_final_state = state(ref_final)
    res["after_redelivery_matches_reference"] = state(v) == ref_final_state
    dup = reference(w, stream, len(stream))
    before = state(dup)
    for t, wire, meta in stream[-G:]:                     # acknowledgements lost after commit: duplicates arrive
        dup.ingest(wire, stream[-1][0], meta)
    res["redelivered_committed_change_nothing"] = state(dup) == before
    return res


def v_attach_store(v, store):
    """The auditor reads raw objects from the verifier's store: give the recovered verifier the durable blobs."""
    v.store = store
    return v


def baseline_case(w, stream, k, tmp):
    path = os.path.join(tmp, f"hist-{k}.db")
    p = mp.get_context("fork").Process(target=child, args=(w, stream, path, "after_commit", k, False))
    p.start(); p.join()
    import sqlite3
    db = sqlite3.connect(path)
    return {"stage": "historical-store-after_commit", "commit": k, "crashed": p.exitcode == 77,
            "blobs": db.execute("SELECT COUNT(*) FROM blobs").fetchone()[0],
            "evidence_records_durable": db.execute("SELECT COUNT(*) FROM alog").fetchone()[0],
            "registry_rows_durable": db.execute("SELECT COUNT(*) FROM kv").fetchone()[0]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seeds", type=int, nargs="+", default=[3001, 3002, 3003])
    a = ap.parse_args()
    results = []
    for seed in a.seeds:
        w, stream = record_stream(seed)
        ref_final = reference(w, stream, len(stream))
        ref_final.finalize(stream[-1][0])
        n_commits = len(stream) // G
        tmp = tempfile.mkdtemp(prefix="pbti-crash-")
        db_fs = env_preflight.require_disk_backed(tmp)["fstype"]
        for stage in ("mid_transaction", "before_commit", "after_commit", "between_commits"):
            for k in (0, n_commits // 3, (2 * n_commits) // 3, n_commits - 1):
                results.append({"seed": seed, "receipts": len(stream), **one_case(w, stream, ref_final, stage, k, tmp)})
        results.append({"seed": seed, "receipts": len(stream), **baseline_case(w, stream, n_commits // 2, tmp)})
    checks = ("evidence_is_reference_prefix", "state_matches_reference_prefix", "committed_multiple_of_group",
              "audit_pass", "after_redelivery_matches_reference", "redelivered_committed_change_nothing", "crashed")
    durable = [r for r in results if "audit_pass" in r]
    summary = {c: sum(bool(r.get(c)) for r in durable) for c in checks}
    summary["durable_cases"] = len(durable)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps({"group_size": G, "summary": summary, "cases": results,
                                       "db_fs": db_fs}, indent=1))
    print(json.dumps(summary))
    print(json.dumps([r for r in results if r["stage"].startswith("historical")]))


if __name__ == "__main__":
    main()
