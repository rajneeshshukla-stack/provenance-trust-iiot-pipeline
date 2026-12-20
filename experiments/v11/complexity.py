#!/usr/bin/env python3
"""E11-07: end-to-end and lifecycle cost versus Proposition 1's identity-state locality (Reviewer 2 points 5, 6).

Deterministic counts (state changes, tainted identities, recomputed windows) and wall-clock timings on the real
verifier (run timings on an idle host):
  M1 admission time against registry size          M2 revocation with compromise time: n committed per credential
  M3 derived-window recomputation against window size m   M4 gap closure of g missing sequence numbers
  M5 reviewed release against the number of open cases r (PBTI-R and B5)   M6 c credentials revoked together

usage: python3 experiments/v11/complexity.py --out results/v11/E11-07_complexity.json
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from pbti.b5_corrected import B5Corrected                              # noqa: E402
from pbti.crypto import sha256_hex                                     # noqa: E402
from pbti.realtime import EdgeEncoder, Topology, build_identity        # noqa: E402
from pbti.review import RELEASABLE, AutoReviewer, sign_decision        # noqa: E402
from pbti.verifier import PBTIVerifier, VerifierConfig                 # noqa: E402


def setup(n_dev=1, cls=PBTIVerifier, window_ms=10_000, params=None, seed=7):
    topo = Topology(seed, 1, n_dev, legacy_per_gw=0)
    trust, policy, keys, vkeys = build_identity(topo)
    doc = dict(policy.current().doc)
    rid, rkid, rsk = AutoReviewer.provision(trust, b"complexity")
    doc["reviewers"] = {rid: {"may_release": list(RELEASABLE), "active": True}}
    if params:
        doc["params"] = dict(doc["params"], **params)
    policy.versions.clear()
    policy.update(doc, 0)
    v = cls(trust, policy, vkeys, cfg=VerifierConfig(window_ms=window_ms))
    return topo, trust, v, EdgeEncoder("PBTI", topo, keys), (rid, rkid, rsk)


def meta(topo):
    return {"tid": topo.wid(1)}


def feed(topo, v, enc, n, n_dev=1, t0=1_000, step=1_000, rng=None, timer=None):
    rng = rng or random.Random(3)
    t = t0
    for i in range(n):
        j = 1 + i % n_dev
        t = t0 + (i // n_dev) * step
        w = enc.encode(1, j, t, {"temp_c": round(rng.uniform(40, 80), 2)})
        if timer is not None and i >= n - timer["last"]:
            a = time.perf_counter_ns()
            v.ingest(w, t, meta(topo))
            timer["ns"].append(time.perf_counter_ns() - a)
        else:
            v.ingest(w, t, meta(topo))
    return t


def timed(obj, name, sink):
    fn = getattr(obj, name)

    def wrapped(*a, **kw):
        a0 = time.perf_counter_ns()
        r = fn(*a, **kw)
        sink[name] = sink.get(name, 0) + time.perf_counter_ns() - a0
        return r
    setattr(obj, name, wrapped)


def m1():
    out = []
    for n in (1_000, 4_000, 16_000, 64_000):
        topo, trust, v, enc, _ = setup(24)
        timer = {"last": 1_000, "ns": []}
        feed(topo, v, enc, n, n_dev=24, timer=timer)
        ns = sorted(timer["ns"])
        out.append({"committed_before": n - 1_000, "receipts": n, "median_us": ns[len(ns) // 2] / 1e3,
                    "p90_us": ns[int(0.9 * len(ns))] / 1e3})
    return out


def revocation_run(n_per_key, n_keys=1, frac=0.5, window_ms=10_000):
    topo, trust, v, enc, _ = setup(n_keys, window_ms=window_ms)
    end = feed(topo, v, enc, n_per_key * n_keys, n_dev=n_keys)
    v.advance(end + 2_000)
    versions_before = v.proc.n_versions
    events_before = len(v.reg.state_events)
    records_before = len(v.evidence.records)
    t_comp = 1_000 + int(n_per_key * (1 - frac)) * 1_000
    for j in range(1, n_keys + 1):
        trust.revoke(f"dk:{topo.dids(1)[j - 1]}:1", end + 3_000, t_comp, "incident")
    sink: dict = {}
    timed(v, "_apply_taints", sink)
    timed(v.proc, "emit", sink)
    v.advance(end + 3_000)
    changed = [e for e in v.reg.state_events[events_before:]]
    return {"n_per_credential": n_per_key, "credentials": n_keys, "tainted_fraction": frac, "window_ms": window_ms,
            "identities_tainted": v.taint_events, "registry_state_changes": len(changed),
            "derived_versions_emitted": v.proc.n_versions - versions_before,
            "evidence_records_added": len(v.evidence.records) - records_before,
            "apply_taints_ms": sink.get("_apply_taints", 0) / 1e6,
            "emit_ms": sink.get("emit", 0) / 1e6}


def m3():
    out = []
    for m in (10, 100, 1_000, 10_000):
        topo, trust, v, enc, _ = setup(1, window_ms=m * 1_000)
        end = feed(topo, v, enc, m)                                 # one window of m observations
        v.advance(end + 2_000)
        key = next(iter(v.proc.where))
        sink: dict = {}
        v.proc.remove(key, "CONTEST_CORRECTION")
        timed(v.proc, "emit", sink)
        v.proc.emit(end + 3_000)
        out.append({"window_members": m, "recompute_ms": sink["emit"] / 1e6,
                    "lineage_inputs": len(v.proc.versions[v.proc._wkey(key[0].replace("-d", "-a"), 1_000 + 1)][-1]["inputs"])
                    if v.proc._wkey(key[0].replace("-d", "-a"), 1_001) in v.proc.versions else None})
    return out


def m4():
    out = []
    for g in (10, 100, 1_000, 10_000):
        topo, trust, v, enc, _ = setup(1, params={"gap_close_ms": 5_000, "max_seq_jump": 10 ** 6})
        did = topo.dids(1)[0]
        v.ingest(enc.encode(1, 1, 1_000, {"temp_c": 1.0}), 1_000, meta(topo))
        for i in range(g):                                         # produced, never delivered
            enc.encode(1, 1, 2_000 + i, {"temp_c": 1.0})
        v.ingest(enc.encode(1, 1, 3_000 + g, {"temp_c": 1.0}), 3_000 + g, meta(topo))
        before = len(v.reg.state_events)
        v.advance(3_000 + g + 10_000)
        out.append({"missing_sequence_numbers": g, "declared_lost": v.lost_declared,
                    "slot_state_changes": len(v.reg.state_events) - before, "slots": len(v.reg.slots), "did": did})
    return out


def release_cases(v, rid, rkid, rsk, t):
    times = []
    for wd, c in sorted(v.qcases.items(), key=lambda kv: kv[1]["eid"][2] if kv[1].get("eid") else 0):
        if c["state"] != "QUARANTINED":
            continue
        a = time.perf_counter_ns()
        snap = v.open_review(wd, rid, t)
        if snap is None:
            continue
        v.apply_review(sign_decision({"case": wd, "reviewer": rid, "rkid": rkid, "decision": "RELEASE",
                                      "reason": "MANUAL", "snapshot": snap, "t": t}, rsk), t)
        times.append(time.perf_counter_ns() - a)
    return sorted(times)


def m5():
    out = []
    for r in (100, 400, 1_600, 6_400):
        # PBTI-R: r stale observations quarantined, then released one by one
        topo, trust, v, enc, (rid, rkid, rsk) = setup(1, params={"h_max_ms": 1_000})
        for i in range(r):
            w = enc.encode(1, 1, 1_000 + i, {"temp_c": 1.0})
            v.ingest(w, 100_000 + i, meta(topo))
        ns = release_cases(v, rid, rkid, rsk, 100_000 + r + 1_000)
        out.append({"system": "PBTI-R", "open_cases": r, "released": len(ns), "median_us": ns[len(ns) // 2] / 1e3,
                    "total_ms": sum(ns) / 1e6})
        # B5: a fork at seq 0 holds r later observations
        topo, trust, v, enc, (rid, rkid, rsk) = setup(1, cls=B5Corrected)
        first = enc.encode(1, 1, 1_000, {"temp_c": 1.0})
        v.ingest(first, 1_000, meta(topo))
        enc.state[topo.dids(1)[0]][1] = 0
        enc.state[topo.dids(1)[0]][2] = None
        v.ingest(enc.encode(1, 1, 1_001, {"temp_c": 2.0}), 1_001, meta(topo))   # conflicting seq 0
        enc.state[topo.dids(1)[0]][1] = 1
        for i in range(r):
            w = enc.encode(1, 1, 2_000 + i, {"temp_c": 1.0})
            v.ingest(w, 2_000 + i, meta(topo))
        ns = release_cases(v, rid, rkid, rsk, 2_000 + r + 1_000)
        out.append({"system": "B5", "open_cases": r, "released": len(ns), "median_us": ns[len(ns) // 2] / 1e3,
                    "total_ms": sum(ns) / 1e6})
    return out


def slope(xs, ys):
    import math
    lx, ly = [math.log(x) for x in xs], [math.log(max(y, 1e-9)) for y in ys]
    mx, my = sum(lx) / len(lx), sum(ly) / len(ly)
    return sum((a - mx) * (b - my) for a, b in zip(lx, ly)) / sum((a - mx) ** 2 for a in lx)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    res = {"M1_admission": m1(),
           "M2_revocation": [revocation_run(n) for n in (100, 1_000, 10_000, 50_000)],
           "M3_window": m3(), "M4_gap": m4(), "M5_review": m5(),
           "M6_credentials": [revocation_run(1_000, n_keys=c) for c in (1, 4, 16)]}
    res["log_log_slopes"] = {
        "admission_median_vs_registry": slope([r["receipts"] for r in res["M1_admission"]],
                                              [r["median_us"] for r in res["M1_admission"]]),
        "apply_taints_vs_n": slope([r["n_per_credential"] for r in res["M2_revocation"]],
                                   [r["apply_taints_ms"] for r in res["M2_revocation"]]),
        "emit_vs_n": slope([r["n_per_credential"] for r in res["M2_revocation"]],
                           [r["emit_ms"] for r in res["M2_revocation"]]),
        "recompute_vs_window": slope([r["window_members"] for r in res["M3_window"]],
                                     [r["recompute_ms"] for r in res["M3_window"]]),
        "release_median_vs_cases_pbtir": slope([r["open_cases"] for r in res["M5_review"] if r["system"] == "PBTI-R"],
                                               [r["median_us"] for r in res["M5_review"] if r["system"] == "PBTI-R"]),
        "release_median_vs_cases_b5": slope([r["open_cases"] for r in res["M5_review"] if r["system"] == "B5"],
                                            [r["median_us"] for r in res["M5_review"] if r["system"] == "B5"])}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1))
    print(json.dumps(res["log_log_slopes"], indent=1))
    for k in ("M2_revocation", "M4_gap", "M5_review", "M6_credentials"):
        for r in res[k]:
            print(k, r)


if __name__ == "__main__":
    main()
