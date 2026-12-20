#!/usr/bin/env python3
"""AUD-12: exhaustive enumeration of one buffered or live statement over the factors that can matter.

usage: python3 experiments/v11/aud12_exhaustive.py OUT.json
Every combination of: which of the statement's two keys are revoked; which are not yet valid before 10 s; live or
buffered; receipt before or after 10 s; revocation before or after receipt; compromise time absent, before or after the
statement's time stamp; a retransmission after 10 s or none; an authorized review soon after receipt, after 10 s, or
none.  Checked per trace on the verifier of this checkout: (P1) an authoritative statement was received at least once,
before it became authoritative, with both keys valid; (P2) the specification oracle also makes it authoritative.
Exit 0 if P1 and P2 hold on every trace, 3 otherwise (a crash exits 1).  The random-trace property test (aud12_property.py) does not
reach this release path, which is why this enumeration exists.
"""
from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import differential_oracle as D                    # noqa: E402
from aud12_property import violations              # noqa: E402
from pbti.v11.trace_harness import TraceRun        # noqa: E402

NBF = 10_000
PARAMS = {"skew_max_ms": 1_000, "h_max_ms": 20_000, "retry_window_ms": 3_000, "rotation_grace_ms": 2_000,
          "max_seq_jump": 5, "epoch_drain_ms": 30_000, "gap_close_ms": 30_000, "on_revoked_buffered": "quarantine"}
KEYSETS = ("none", "origin", "relay", "both")
FACTORS = {"revoked": KEYSETS, "early": KEYSETS, "mode": ("buffered", "live"), "receipt": (3_000, 12_000),
           "revocation": ("before", "after"), "t_comp": ("absent", "before_ts", "after_ts"),
           "retransmit": (False, True), "review": ("soon", "late", "none")}


def trace(f: dict) -> dict:
    keys = {"dk-d1": {"kind": "device", "owner": "d1", "nbf": 0, "exp": 10 ** 9},
            "dk-d1new": {"kind": "device", "owner": "d1", "nbf": NBF, "exp": 10 ** 9},
            "wk-g1": {"kind": "workload", "owner": "g1", "nbf": 0, "exp": 10 ** 9},
            "wk-g1new": {"kind": "workload", "owner": "g1", "nbf": NBF, "exp": 10 ** 9}}
    origin = "dk-d1new" if f["early"] in ("origin", "both") else "dk-d1"
    relay = "wk-g1new" if f["early"] in ("relay", "both") else "wk-g1"
    t, ts = f["receipt"], f["receipt"] - 1_500
    m = {"t": t, "type": "msg", "id": "m1", "did": "d1", "aid": "a1", "ep": 0, "seq": 0, "prev_msg": None,
         "value": 1, "ts": ts, "origin_key": origin, "gateway": "g1", "relay_key": relay, "mode": f["mode"],
         "tamper": None}
    t_comp = {"absent": None, "before_ts": ts - 500, "after_ts": ts + 500}[f["t_comp"]]
    t_rev = t - 1_000 if f["revocation"] == "before" else t + 100
    revoked = {"none": [], "origin": [origin], "relay": [relay], "both": [origin, relay]}[f["revoked"]]
    events = [m] + [{"t": t_rev, "type": "revoke", "key": k, "t_comp": t_comp} for k in revoked]
    if f["retransmit"]:
        events.append(dict(m, t=max(t + 200, NBF + 500), id="m2"))  # the message id is not signed: byte-identical
    if f["review"] != "none":
        events.append({"t": t + 1_500 if f["review"] == "soon" else max(t + 1_500, NBF + 1_000), "type": "review",
                       "message": "m1"})
    return {"params": PARAMS, "release_evidence": "discretionary",
            "devices": {"d1": {"asset": "a1", "signing": True}}, "gateways": {"g1": {"relay": ["d1"]}}, "keys": keys,
            "events": sorted(events, key=lambda e: e["t"]), "end_t": 30_000}


def main(out: str) -> int:
    oracle = D.load_oracle()
    records, by = [], {}
    for values in itertools.product(*FACTORS.values()):
        f = dict(zip(FACTORS, values))
        tr = trace(f)
        run = TraceRun(tr)
        first = {}
        ingest = run.v.ingest

        def record(wire, t, meta=None, waive=frozenset(), log=True):
            r = ingest(wire, t, meta, waive, log)
            if log and not first:
                first.update(disp=r.disp, why=r.why)
            return r
        run.v.ingest = record
        impl = run.run()
        spec = oracle.run(json.loads(json.dumps(tr)))
        authoritative = bool(impl["authoritative"])
        p1 = bool(violations(run.v))
        p2 = authoritative and not spec["authoritative"]
        records.append([first["disp"], first["why"], int(authoritative), int(p1), int(p2)])
        g = by.setdefault(f"revoked={f['revoked']} early={f['early']}",
                          {"traces": 0, "authoritative": 0, "P1_violations": 0, "beyond_specification": 0})
        g["traces"] += 1
        g["authoritative"] += authoritative
        g["P1_violations"] += p1
        g["beyond_specification"] += p2
    res = {"factors": {k: list(v) for k, v in FACTORS.items()}, "traces": len(records),
           "authoritative": sum(r[2] for r in records), "P1_violations": sum(r[3] for r in records),
           "beyond_specification": sum(r[4] for r in records), "by_keys": by,
           "record_columns": ["first_disposition", "first_reason", "authoritative", "P1_violation",
                              "beyond_specification"], "records": records}
    Path(out).write_text(json.dumps(res), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("traces", "authoritative", "P1_violations", "beyond_specification")}))
    for k, g in by.items():
        if g["P1_violations"] or g["beyond_specification"]:
            print(" ", k, g)
    return 3 if res["P1_violations"] or res["beyond_specification"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
