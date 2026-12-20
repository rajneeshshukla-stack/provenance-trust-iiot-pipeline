#!/usr/bin/env python3
"""Control trace for the legacy-device gateway handover (raised by the specification-derived oracle's author).

Legacy statements are signed by the relaying gateway, which assigns epochs in its own namespace (1000*g + boot).
The verifier compares epochs numerically per device.  A legacy device first attested by gateway 2 (epoch 2000) and
then handed over to gateway 1 (epoch 1000) is checked against the "newer" epoch 2000.

usage: python3 experiments/v11/legacy_handover.py --out results/v11/legacy_handover.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from pbti.v11.epoch_namespace import NamespacedEpochPBTI  # noqa: E402
from pbti.v11.trace_harness import TraceRun      # noqa: E402
from pbti.verifier import VerifierConfig         # noqa: E402

PARAMS = {"skew_max_ms": 5_000, "h_max_ms": 3_600_000, "retry_window_ms": 30_000, "rotation_grace_ms": 3_600_000,
          "max_seq_jump": 100_000, "epoch_drain_ms": 3_600_000, "gap_close_ms": 3_600_000,
          "on_revoked_buffered": "quarantine"}          # PBTI defaults


def msg(t, mid, gw, ep, seq, prev):
    return {"t": t, "type": "msg", "id": mid, "did": "d1", "aid": "a1", "ep": ep, "seq": seq, "prev_msg": prev,
            "value": 10, "ts": t - 10, "origin_key": f"wk-{gw}", "gateway": gw, "relay_key": f"wk-{gw}",
            "mode": "live", "tamper": None}


def run(order, handover_t, fixed=False, reboot=False):
    first, second = order
    ep = {"g1": 1000, "g2": 2000}
    ev = [msg(1_000 + 1_000 * i, f"a{i}", first, ep[first], i, f"a{i - 1}" if i else None) for i in range(3)]
    ev += [msg(handover_t + 1_000 * i, f"b{i}", second, ep[second], i, f"b{i - 1}" if i else None) for i in range(3)]
    if reboot:     # second gateway reboots (next epoch of its namespace), then delayed old-epoch data arrive
        ev += [msg(handover_t + 10_000, "r0", second, ep[second] + 1, 0, None),
               msg(handover_t + 10_000 + 3_700_000, "late", second, ep[second], 3, "b2")]
    trace = {"params": dict(PARAMS), "devices": {"d1": {"asset": "a1", "signing": False}},
             "gateways": {"g1": {"relay": ["d1"]}, "g2": {"relay": ["d1"]}},
             "keys": {"wk-g1": {"kind": "workload", "owner": "g1", "nbf": 0, "exp": 10 ** 9},
                      "wk-g2": {"kind": "workload", "owner": "g2", "nbf": 0, "exp": 10 ** 9}},
             "events": ev, "end_t": handover_t + 10_000}
    if reboot:
        trace["end_t"] = handover_t + 3_800_000
    factory = (lambda t, p, v: NamespacedEpochPBTI(t, p, v, cfg=VerifierConfig())) if fixed else None
    out = TraceRun(trace, factory).run()
    res = {"from": first, "to": second, "handover_at_ms": handover_t, "namespace_fix": fixed,
           "new_gateway_dispositions": [out["reasons"][f"b{i}"] for i in range(3)]}
    if reboot:
        res["old_epoch_after_reboot"] = out["reasons"]["late"]
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    cases = [run(o, t, fixed=f) for f in (False, True) for o in (("g2", "g1"), ("g1", "g2"))
             for t in (10_000, 3_700_000)]
    cases += [run(("g2", "g1"), 10_000, fixed=f, reboot=True) for f in (False, True)]
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(cases, indent=1))
    for c in cases:
        print(c)


if __name__ == "__main__":
    main()
