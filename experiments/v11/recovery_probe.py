#!/usr/bin/env python3
"""Probes of the two gaps that the audit of the AUD-12 correction found (both older than it, neither exercised by any reported
campaign) and that Amendment 06 corrected (AUD-13 recovery, AUD-14 reviewer credential window).  On the candidate before the
corrections (tag v11-candidate-aud12) the probe shows the gaps (results/v11/correction/recovery_probe_before_aud13_14.json);
on the final candidate it shows recovery stopping where the configuration is wrong and the decisions of an out-of-window
reviewer refused (results/v11/correction_final/recovery_probe.json).  Not itself a test: tests/v11/test_recovery.py,
tests/v11/test_reviewer_validity.py and experiments/v11/recovery_cases.py are.

(1) Crash recovery (src/pbti/v11/durable.py) after a reviewed release:
    a. the recovered evidence log has one record more and a different Merkle root than the log written live
       (replay feeds the stored re-admission record to ingest as if it were a delivery);
    b. a log written under release-evidence policy "none" (the release was refused) recovers under the default
       "discretionary" policy and the statement becomes authoritative (recover() restores no release-evidence policy,
       witness or compromise bounds; the offline auditor does);
    c. a log written by the evaluated implementation (statement received only before its key's validity start, then
       released) recovers as authoritative under version 1.1, through the replayed re-admission record.
(2) The validity window of the reviewer's credential is not checked: a release signed with a not-yet-valid or an
    expired reviewer credential succeeds.

usage: python3 experiments/v11/recovery_probe.py OUT.json        (reads and writes nothing else; databases in a temporary
directory, removed afterwards).  Written from the independent audit's probes (12_Independent_Review/REMEDIATION_AUDIT.md).
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import pbti.verifier as CAND                                                # noqa: E402
from pbti.crypto import keypair_from_seed, sha256_hex                        # noqa: E402
from pbti.envelope import LogicalObs, pbti_sign_obs, pbti_wire               # noqa: E402
from pbti.identity import TrustRegistry                                      # noqa: E402
from pbti.policy import PolicyStore                                          # noqa: E402
from pbti.review import RELEASABLE, AutoReviewer, sign_decision              # noqa: E402
from pbti.v11 import durable                                                 # noqa: E402

SEED, WID, NBF = b"recovery-probe", "spiffe://plant-a.example/gw1", 100_000
PARAMS = {"skew_max_ms": 1_000, "h_max_ms": 500_000, "retry_window_ms": 3_000, "rotation_grace_ms": 2_000,
          "max_seq_jump": 5, "epoch_drain_ms": 500_000, "gap_close_ms": 500_000, "on_revoked_buffered": "quarantine"}


def evaluated_module():
    """The byte-exact verifier of the evaluated implementation, loaded into the pbti package namespace."""
    spec = importlib.util.spec_from_file_location("pbti._evaluated_verifier", ROOT / "evaluated_implementation" / "verifier.py")
    mod = importlib.util.module_from_spec(spec)
    mod.__package__ = "pbti"
    sys.modules["pbti._evaluated_verifier"] = mod
    spec.loader.exec_module(mod)
    return mod


def identity(x509: bool = True, rev_nbf: int = -60_000, rev_exp: int = 10 ** 9):
    trust = TrustRegistry(SEED, use_x509=x509)
    sk = {}
    for kid, kind, subj, nbf in (("dk-ok", "device", "d1", -60_000), ("dk-early", "device", "d1", NBF),
                                 ("wk-ok", "workload", WID, -60_000)):
        s, p = keypair_from_seed(SEED, kid)
        sk[kid] = s
        trust.issue(kid, kind, subj, p, nbf, 10 ** 9)
    rid, rkid, rsk = AutoReviewer.provision(trust, SEED, nbf_ms=rev_nbf, exp_ms=rev_exp)
    doc = {"devices": {"d1": {"assets": ["a1"], "origin": "device", "schemas": ["telemetry.v1"], "active": True}},
           "workloads": {WID: {"relay": ["d1"], "active": True}},
           "reviewers": {rid: {"may_release": list(RELEASABLE), "active": True}}, "params": dict(PARAMS)}
    return trust, PolicyStore(doc, 0), keypair_from_seed(SEED, "vk"), sk, (rid, rkid, rsk)


def wire(sk, origin: str, relay: str = "wk-ok", ts: int = 1_000, value: int = 1) -> bytes:
    o = LogicalObs("d1", "a1", 0, 0, ts, "telemetry.v1", {"v": value}, "m", None)
    obs, osig = pbti_sign_obs(o, sk[origin], origin)
    return pbti_wire(obs, osig, WID, relay, sk[relay], ts, "buffered")


def review(v, rk, w: bytes, t: int) -> str:
    rid, rkid, rsk = rk
    wd = sha256_hex(w)
    snap = v.open_review(wd, rid, t)
    d = sign_decision({"case": wd, "reviewer": rid, "rkid": rkid, "decision": "RELEASE", "reason": "MANUAL",
                       "snapshot": snap, "t": t}, rsk)
    return v.apply_review(d, t)["outcome"]


def summary(v) -> dict:
    recs = [json.loads(x) for x in v.evidence.records]
    return {"records": [[x.get("type", "RECEIPT"), x.get("disp"), (x.get("why") or "").split(":")[0]] for x in recs],
            "authoritative": sum(1 for _ in v.authoritative()),
            "last_root": v.evidence.checkpoints[-1]["root"][:12] if v.evidence.checkpoints else None}


def reviewed_release(mod, path: Path, origin: str, *, revoked: bool, release_evidence: str | None = None,
                     review_t: int = NBF + 10_000, end: int = NBF + 20_000, value: int = 1):
    trust, policy, vkeys, sk, rk = identity()
    if revoked:
        trust.revoke("wk-ok", 9_000, 50_000, "probe")
    store = durable.DurableStore(str(path), fresh=True)
    v = durable.attach_durability(mod.PBTIVerifier(trust, policy, vkeys, store=store), store)
    if release_evidence:
        v.release_evidence = release_evidence
    w = wire(sk, origin, value=value)
    receipt = v.ingest(w, 10_000, {"tid": WID})
    v.advance(review_t)
    outcome = review(v, rk, w, review_t) if sha256_hex(w) in v.qcases else "NO_CASE"
    v.finalize(end)
    return (trust, policy, vkeys), v, receipt, outcome, end


def recovered(path: Path, ids, end: int):
    trust, policy, vkeys = ids
    rv, _ = durable.recover(str(path), trust, policy, vkeys)
    rv.finalize(end)
    return rv


def main() -> int:
    out_path = Path(sys.argv[1])
    tmp = Path(tempfile.mkdtemp(prefix="recovery_probe_"))
    res: dict = {"note": "limits of the reference implementation found by the audit of version 1.1; see module docstring"}
    try:
        # (1a) any reviewed release: the recovered log is not the live log
        ids, v, r, outcome, end = reviewed_release(CAND, tmp / "a.db", "dk-ok", revoked=True)
        rv = recovered(tmp / "a.db", ids, end)
        res["reviewed_release"] = {"receipt": [r.disp, r.why], "review": outcome, "live": summary(v), "recovered": summary(rv),
                                   "same_log": summary(v) == summary(rv),
                                   "extra_records": len(summary(rv)["records"]) - len(summary(v)["records"])}
        # (1b) the deployment's release-evidence policy is not restored
        ids, v, r, outcome, end = reviewed_release(CAND, tmp / "c.db", "dk-ok", revoked=True, release_evidence="none",
                                                   review_t=20_000, end=30_000, value=666)
        try:                                                     # the default policy, as a deployment that forgot its configuration
            rv = recovered(tmp / "c.db", ids, end)
            res["policy_none_recovery"] = {"review": outcome, "live_authoritative": summary(v)["authoritative"],
                                           "recovered_authoritative": summary(rv)["authoritative"],
                                           "recovered_release_evidence": rv.release_evidence}
        except RuntimeError as e:                                # corrected recovery stops here
            res["policy_none_recovery"] = {"review": outcome, "live_authoritative": summary(v)["authoritative"],
                                           "recovery": "stopped: " + str(e).split(":")[0]}
        # (1c) a log written by the evaluated implementation, recovered by version 1.1
        ids, v, r, outcome, end = reviewed_release(evaluated_module(), tmp / "b.db", "dk-early", revoked=True)
        res["evaluated_log_recovered_by_1_1"] = {"live_receipt": [r.disp, r.why], "review": outcome,
                                                 "live_authoritative": summary(v)["authoritative"]}
        try:
            res["evaluated_log_recovered_by_1_1"]["recovered"] = summary(recovered(tmp / "b.db", ids, end))
        except RuntimeError as e:                                # corrected recovery refuses a log of another version
            res["evaluated_log_recovered_by_1_1"]["recovery"] = "stopped: " + str(e).split(":")[0]
        # (2) validity window of the reviewer's credential
        cred = []
        for label, nbf, exp in (("valid", -60_000, 10 ** 9), ("not yet valid", 900_000, 10 ** 9), ("expired", -60_000, 5_000)):
            for x509 in (True, False):
                trust, policy, vkeys, sk, rk = identity(x509, nbf, exp)
                v = CAND.PBTIVerifier(trust, policy, vkeys)
                w = wire(sk, "dk-ok", ts=1_000)
                rec = v.ingest(w, 600_000, {"tid": WID})                  # STALE_TS: a releasable reason
                v.advance(700_000)
                outcome = review(v, rk, w, 700_000)
                cred.append({"reviewer_credential": label, "x509": x509, "receipt": rec.why.split(":")[0], "review": outcome,
                             "authoritative": sum(1 for _ in v.authoritative())})
        res["reviewer_credential_validity"] = cred
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    out_path.write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "note"}, indent=1)[:3000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
