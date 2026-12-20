#!/usr/bin/env python3
"""E11-12b (Amendment 06, AUD-13): crash recovery of logs that contain reviews.  The 48 crash cases of E11-12 (crash_recovery.py)
use streams without a reviewer; these cases cover the reviewed release under every release-evidence policy.

For each policy variant (discretionary; none; witness that proves the statement older than the compromise; witness that
does not), each review scenario (a statement quarantined under a revoked relay key and released; a stale statement released;
the same rejected) and each crash point (after the review committed; after the receipt committed, before the review), the
run is repeated with a process crash at that point and a recovery from the database with the deployment's configuration,
and the recovered verifier (continued with the review, if it had not happened yet) must equal the uninterrupted one: the same
evidence records, the same authority, the same Merkle root.  Negative controls: recovery under the wrong policy, or without
the witness, must stop with `replay diverged`; a log written by the evaluated implementation must not recover as authoritative.

usage: python3 experiments/v11/recovery_cases.py OUT.json        (exit 0 if every case behaves as stated)
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import recovery_probe as P                      # noqa: E402
from pbti.crypto import sha256_hex              # noqa: E402
from pbti.review import sign_decision           # noqa: E402
from pbti.v11 import durable                    # noqa: E402


class Witness:
    """A time-stamping witness stub: proves (or does not) that the statement existed before the compromise bound."""
    def __init__(self, answer: bool):
        self.answer = answer

    def proves_before(self, digest, t_low):
        return self.answer


POLICIES = {"discretionary": ("discretionary", None), "none": ("none", None),
            "witness-proves": ("witness", Witness(True)), "witness-silent": ("witness", Witness(False))}
WRONG = {"none": {},                                                          # the default policy would release
         "witness-proves": {"release_evidence": "witness", "witness": None}}   # the witness is missing: no release
SCENARIOS = {"revoked-relay-release": dict(revoked=True, decision="RELEASE"),
             "stale-release": dict(revoked=False, decision="RELEASE"),
             "stale-reject": dict(revoked=False, decision="REJECT")}


def decide(v, rk, wire, t, decision):
    rid, rkid, rsk = rk
    wd = sha256_hex(wire)
    snap = v.open_review(wd, rid, t)
    d = sign_decision({"case": wd, "reviewer": rid, "rkid": rkid, "decision": decision, "reason": "MANUAL", "snapshot": snap,
                       "t": t}, rsk)
    return v.apply_review(d, t)["outcome"]


def start(path, policy, revoked):
    trust, pol, vkeys, sk, rk = P.identity()
    if revoked:
        trust.revoke("wk-ok", 9_000, 50_000, "case")
    store = durable.DurableStore(str(path), fresh=True)
    v = durable.attach_durability(P.CAND.PBTIVerifier(trust, pol, vkeys, store=store), store)
    name, witness = POLICIES[policy]
    v.release_evidence, v.witness = name, witness
    t_rx = 10_000 if revoked else 600_000
    w = P.wire(sk, "dk-ok", ts=1_000)
    v.ingest(w, t_rx, {"tid": P.WID})
    store.flush()                                    # the receipt's transaction is committed
    return (trust, pol, vkeys), v, store, w, rk, t_rx


def recover(path, ids, policy, end=None):
    name, witness = POLICIES[policy]
    rv, _ = durable.recover(str(path), *ids, release_evidence=name, witness=witness)
    if end is not None:
        rv.finalize(end)
    return rv


def case(tmp, policy, scenario, crash):
    sc = SCENARIOS[scenario]
    end = 700_000 if not sc["revoked"] else 30_000
    ids, v, store, w, rk, t_rx = start(tmp / "live.db", policy, sc["revoked"])
    t_rv = t_rx + 10_000 if sc["revoked"] else 700_000
    outcome = decide(v, rk, w, t_rv, sc["decision"])
    v.finalize(end)                                  # the uninterrupted run
    ref = P.summary(v)
    if crash == "after-review":
        rv = recover(tmp / "live.db", ids, policy, end)
    else:                                            # crash after the receipt committed; recover, then the review happens
        ids2, v2, store2, w2, rk2, _ = start(tmp / "crash.db", policy, sc["revoked"])
        del v2                                       # the process dies here
        rv = recover(tmp / "crash.db", ids2, policy)
        decide(rv, rk2, w2, t_rv, sc["decision"])
        rv.finalize(end)
    rec = P.summary(rv)
    # negative control, where a wrong configuration changes the outcome: it must stop recovery, not recover silently
    control = None
    if sc["revoked"] and sc["decision"] == "RELEASE" and policy in WRONG and crash == "after-review":
        try:
            durable.recover(str(tmp / "live.db"), *ids, **WRONG[policy])
            control = "recovered silently"
        except RuntimeError as e:
            control = "stopped: " + str(e).split(":")[0]
    return {"policy": policy, "scenario": scenario, "crash": crash, "outcome": outcome, "live_authoritative": ref["authoritative"],
            "recovered_authoritative": rec["authoritative"], "same_log_authority_and_root": ref == rec,
            "root": ref["last_root"], "wrong_configuration_control": control}


def main() -> int:
    out = Path(sys.argv[1])
    tmp = Path(tempfile.mkdtemp(prefix="recovery_cases_"))
    rows = []
    try:
        for policy in POLICIES:
            for scenario in SCENARIOS:
                for crash in ("after-review", "after-receipt"):
                    rows.append(case(tmp, policy, scenario, crash))
        # a log written by the evaluated implementation for a statement received under a key not yet valid
        ids, v, r, outcome, end = P.reviewed_release(P.evaluated_module(), tmp / "v1.db", "dk-early", revoked=True)
        try:
            rv = P.recovered(tmp / "v1.db", ids, end)
            upgrade = {"result": "recovered", "authoritative": P.summary(rv)["authoritative"]}
        except RuntimeError as e:
            upgrade = {"result": "stopped", "reason": str(e).split(":")[0]}
        upgrade["live_authoritative_under_the_evaluated_implementation"] = P.summary(v)["authoritative"]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    controls = [r["wrong_configuration_control"] for r in rows if r["wrong_configuration_control"]]
    ok = all(r["same_log_authority_and_root"] for r in rows) and len(controls) == 2 \
        and all(c.startswith("stopped: replay diverged") for c in controls) and upgrade["result"] == "stopped"
    res = {"cases": rows, "n_cases": len(rows), "all_recovered_exactly": all(r["same_log_authority_and_root"] for r in rows),
           "wrong_configuration_controls": controls,
           "evaluated_implementation_log": upgrade, "pass": ok}
    out.write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "cases"}, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
