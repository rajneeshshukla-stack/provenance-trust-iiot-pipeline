#!/usr/bin/env python3
"""AUD-12: minimal reproduction.  A statement signed with a key that is not yet valid at receipt can become
authoritative through reviewed release when the other key of the statement is revoked.

usage: python3 experiments/v11/aud12_minimal.py [OUT.json]
Runs four deterministic traces on the verifier in this checkout and reports, for each, the disposition at receipt, the
review outcome and whether the statement is authoritative at the end.  Exit 0 if no case that was received under a
not-yet-valid key became authoritative (corrected behaviour), 3 otherwise (the behaviour of the evaluated verifier);
a crash exits 1.

Cases (keys: dk = device origin key, wk = gateway relay key; review at 11 s, not-before of the new key 10 s):
  A  gateway key revoked, device key not yet valid            (found by the coverage-extended differential test)
  B  device key revoked, gateway key not yet valid            (mirror case; the specification shares it)
  C  the signing device key is itself revoked before its not-before (pre-issued certificate)
  D  control: both keys valid, gateway key revoked            (legitimate release path; must stay releasable)
  E, F  (related, not violations) case D with the device key also revoked after quarantine, its compromise time after
        (E) or before (F) the statement's time stamp: does the revocation waiver cover it?
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import differential_oracle as D                    # noqa: E402  (the specification-derived oracle)
from pbti.v11.trace_harness import TraceRun        # noqa: E402

PARAMS = {"skew_max_ms": 1_000, "h_max_ms": 20_000, "retry_window_ms": 3_000, "rotation_grace_ms": 2_000,
          "max_seq_jump": 5, "epoch_drain_ms": 30_000, "gap_close_ms": 30_000, "on_revoked_buffered": "quarantine"}
NBF_NEW = 10_000
CASES = {                      # revoked key, its declared compromise time, origin key and relay key of the statement
    "A": {"revoke": "wk-g1", "origin": "dk-d1new", "relay": "wk-g1"},
    "B": {"revoke": "dk-d1", "origin": "dk-d1", "relay": "wk-g1new"},
    "C": {"revoke": "dk-d1new", "origin": "dk-d1new", "relay": "wk-g1"},
    "D": {"revoke": "wk-g1", "origin": "dk-d1", "relay": "wk-g1"},
    "E": {"revoke": "wk-g1", "origin": "dk-d1", "relay": "wk-g1", "later": ("dk-d1", 5_000)},
    "F": {"revoke": "wk-g1", "origin": "dk-d1", "relay": "wk-g1", "later": ("dk-d1", 1_200)},
}
NOT_YET_VALID_AT_RECEIPT = {"A", "B", "C"}


def msg(t, mid, seq, prev, ts, origin, relay, mode):
    return {"t": t, "type": "msg", "id": mid, "did": "d1", "aid": "a1", "ep": 0, "seq": seq, "prev_msg": prev,
            "value": seq + 1, "ts": ts, "origin_key": origin, "gateway": "g1", "relay_key": relay, "mode": mode,
            "tamper": None}


def trace(case: dict) -> dict:
    keys = {"dk-d1": {"kind": "device", "owner": "d1", "nbf": 0, "exp": 10 ** 9},
            "dk-d1new": {"kind": "device", "owner": "d1", "nbf": NBF_NEW, "exp": 10 ** 9},
            "wk-g1": {"kind": "workload", "owner": "g1", "nbf": 0, "exp": 10 ** 9},
            "wk-g1new": {"kind": "workload", "owner": "g1", "nbf": NBF_NEW, "exp": 10 ** 9}}
    later = ([{"t": 4_000, "type": "revoke", "key": case["later"][0], "t_comp": case["later"][1]}]
             if "later" in case else [])
    return {"params": PARAMS, "release_evidence": "discretionary", "devices": {"d1": {"asset": "a1", "signing": True}},
            "gateways": {"g1": {"relay": ["d1"]}}, "keys": keys,
            "events": [msg(1_000, "m0", 0, None, 900, "dk-d1", "wk-g1", "live"),
                       {"t": 2_000, "type": "revoke", "key": case["revoke"], "t_comp": 5_000},
                       msg(3_000, "m1", 1, "m0", 1_500, case["origin"], case["relay"], "buffered"),
                       *later, {"t": 11_000, "type": "review", "message": "m1"}],
            "end_t": 20_000}


def run(factory=None) -> dict:
    out = {}
    for name, case in CASES.items():
        r = TraceRun(trace(case), factory).run()
        out[name] = {"disposition": r["dispositions"]["m1"], "reason": r["reasons"]["m1"],
                     "review_outcomes": list(r["reviews"].values()),
                     "authoritative": any(x[0] == "d1" and x[2] == 1 for x in r["authoritative"])}
        spec = D.load_oracle().run(json.loads(json.dumps(trace(case))))
        out[name].update(spec_disposition=spec["dispositions"]["m1"],
                         spec_authoritative=any(x[0] == "d1" and x[2] == 1 for x in spec["authoritative"]))
    return out


def main() -> int:
    res = run()
    bad = sorted(n for n in NOT_YET_VALID_AT_RECEIPT if res[n]["authoritative"])
    for n, v in res.items():
        print(n, v)
    print("authoritative although a key was not yet valid at receipt:", bad or "none")
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(json.dumps({"cases": res, "violations": bad}, indent=1), encoding="utf-8")
    return 3 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
