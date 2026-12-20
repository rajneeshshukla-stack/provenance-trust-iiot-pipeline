#!/usr/bin/env python3
"""E11-09 control traces: sequence jumps, epoch transitions and absent predecessor links, for PBTI as published and
with the optional controls (mandatory prev, epoch advance <= 1, sequence jump <= 120).  Expected outcomes are stated
before execution.  "forged" = the forged statement is authoritative at the end; "current" = the asset's current value
is the forged one at the end; "benign_lost" = legitimate statements that are not authoritative at the end.

usage: python3 experiments/v11/identity_controls.py --out results/v11/E11-09_identity_controls.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from pbti.v11.hardening import HardenedPBTI             # noqa: E402
from pbti.v11.trace_harness import TraceRun             # noqa: E402
from pbti.verifier import VerifierConfig                # noqa: E402

PARAMS = {"skew_max_ms": 5_000, "h_max_ms": 3_600_000, "retry_window_ms": 30_000, "rotation_grace_ms": 3_600_000,
          "max_seq_jump": 100_000, "epoch_drain_ms": 3_000, "gap_close_ms": 3_600_000,
          "on_revoked_buffered": "quarantine"}


def msg(t, mid, ep, seq, value, prev):
    return {"t": t, "type": "msg", "id": mid, "did": "d1", "aid": "a1", "ep": ep, "seq": seq, "prev_msg": prev,
            "value": value, "ts": t - 10, "origin_key": "dk", "gateway": "g1", "relay_key": "wk", "mode": "live",
            "tamper": None}


def genuine(start_t, n, ep=0, seq0=0, prev=None, tag="g"):
    out, p = [], prev
    for i in range(n):
        m = msg(start_t + 1_000 * i, f"{tag}{ep}.{seq0 + i}", ep, seq0 + i, 10, p)
        out.append(m)
        p = m["id"]
    return out


def case(name):
    """(events, forged ids, legit ids)"""
    g = genuine(1_000, 3)                                  # seq 0-2
    if name == "seq_jump_far":
        f = [msg(4_000, "F", 0, 10_000, 99, None)]
        rest = genuine(5_000, 5, seq0=3, prev="g0.2")
    elif name == "seq_jump_far_with_prev":
        f = [msg(4_000, "F", 0, 10_000, 99, "g0.2")]
        rest = genuine(5_000, 5, seq0=3, prev="g0.2")
    elif name == "seq_jump_near":
        f = [msg(4_000, "F", 0, 50, 99, "g0.2")]
        rest = genuine(5_000, 5, seq0=3, prev="g0.2")
    elif name == "epoch_plus_1":
        f = [msg(4_000, "F", 1, 0, 99, None)]
        rest = genuine(9_000, 3, seq0=3, prev="g0.2")      # genuine old-epoch data after the drain period
    elif name == "epoch_plus_5":
        f = [msg(4_000, "F", 5, 0, 99, None)]
        rest = genuine(9_000, 3, seq0=3, prev="g0.2")
    elif name == "gapfill_no_prev":
        f = [msg(4_000, "F", 0, 3, 99, None)]              # genuine seq 3 and every successor suppressed
        rest = []
    elif name == "gapfill_with_prev":
        f = [msg(4_000, "F", 0, 3, 99, "g0.2")]
        rest = []
    elif name == "benign_reboot":
        f = []
        rest = genuine(4_000, 4, ep=1)
    elif name == "benign_loss":
        lost = msg(4_000, "lost", 0, 3, 10, "g0.2")
        f = []
        rest = genuine(5_000, 3, seq0=4, prev="lost")
        return g + rest, [], [m["id"] for m in g + rest], lost
    elif name == "benign_double_reboot_one_lost":
        f = []
        rest = genuine(4_000, 3, ep=2)                     # epoch 1 entirely lost in transit
    ev = g + f + rest
    return ev, [m["id"] for m in f], [m["id"] for m in g + rest], None


CASES = ("seq_jump_far", "seq_jump_far_with_prev", "seq_jump_near", "epoch_plus_1", "epoch_plus_5", "gapfill_no_prev", "gapfill_with_prev",
         "benign_reboot", "benign_loss", "benign_double_reboot_one_lost")
# (forged authoritative, current value forged, legitimate statements lost)
EXPECTED = {
    "PBTI": {"seq_jump_far": (True, True, 0), "seq_jump_far_with_prev": (True, True, 0), "seq_jump_near": (True, True, 0), "epoch_plus_1": (True, True, 3),
             "epoch_plus_5": (True, True, 3), "gapfill_no_prev": (True, True, 0), "gapfill_with_prev": (True, True, 0),
             "benign_reboot": (False, False, 0), "benign_loss": (False, False, 0),
             "benign_double_reboot_one_lost": (False, False, 0)},
    "PBTI-H": {"seq_jump_far": (False, False, 0), "seq_jump_far_with_prev": (False, False, 0), "seq_jump_near": (True, True, 0), "epoch_plus_1": (True, True, 3),
               "epoch_plus_5": (False, False, 0), "gapfill_no_prev": (False, False, 0),
               "gapfill_with_prev": (True, True, 0), "benign_reboot": (False, False, 0),
               "benign_loss": (False, False, 0), "benign_double_reboot_one_lost": (False, False, 3)},
}


def run(system: str, name: str) -> dict:
    built = case(name)
    events, forged, legit, extra = built
    lost_msg = extra
    params = dict(PARAMS)
    factory = None
    if system == "PBTI-H":
        params["max_seq_jump"] = 120
        factory = lambda t, p, v: HardenedPBTI(t, p, v, cfg=VerifierConfig(), require_prev=True, max_epoch_advance=1)  # noqa: E731
    trace = {"params": params, "devices": {"d1": {"asset": "a1", "signing": True}},
             "gateways": {"g1": {"relay": ["d1"]}},
             "keys": {"dk": {"kind": "device", "owner": "d1", "nbf": 0, "exp": 10 ** 9},
                      "wk": {"kind": "workload", "owner": "g1", "nbf": 0, "exp": 10 ** 9}},
             "events": events, "end_t": 20_000}
    tr = TraceRun(trace, factory)
    if lost_msg is not None:
        tr.message(lost_msg)                             # produced (its digest is named) but never delivered
    out = tr.run()
    auth = {(a[1], a[2]) for a in out["authoritative"]}
    by_id = {e["id"]: e for e in events}
    forged_auth = any((by_id[i]["ep"], by_id[i]["seq"]) in auth and by_id[i]["value"] == 99 and
                      [by_id[i]["did"], by_id[i]["ep"], by_id[i]["seq"], 99] in out["authoritative"] for i in forged)
    cur = tr.v.proc.current_value("a1")
    current_forged = bool(cur and b'"v":99' in cur[4])
    lost = sum([by_id[i]["did"], by_id[i]["ep"], by_id[i]["seq"], 10] not in out["authoritative"] for i in legit)
    obs = (forged_auth, current_forged, lost)
    return {"system": system, "case": name, "observed": obs, "expected": EXPECTED[system][name],
            "as_expected": obs == EXPECTED[system][name],
            "dispositions": {k: out["reasons"][k] for k in out["reasons"] if k.startswith("F") or k.startswith("g0.3")}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    res = [run(s, n) for s in EXPECTED for n in CASES]
    ok = sum(r["as_expected"] for r in res)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps({"cases": res, "as_expected": ok, "total": len(res)}, indent=1))
    print(f"{ok}/{len(res)} as expected")
    for r in res:
        print(f"  {'ok ' if r['as_expected'] else 'NO '} {r['system']:7} {r['case']:30} observed={r['observed']} {r['dispositions']}")


if __name__ == "__main__":
    main()
