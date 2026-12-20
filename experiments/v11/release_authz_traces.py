#!/usr/bin/env python3
"""E11-06: deterministic release-time authorization traces (Reviewer 2 point 8).

A gateway relays two signing devices.  For the feed-level configurations an equivocation at seq 2 forks device d1's
feed, so d1's later observations are held after passing admission.  For per-identity containment the analogous held
state is a buffered observation quarantined as STALE_TS.  An authorisation change then happens while the observation
is held, after which an authorized reviewer releases it.  Expected outcomes are stated before execution from the
release semantics of each configuration (see EXPECTED).

usage: python3 experiments/v11/release_authz_traces.py --out results/v11/E11-06_release_traces.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from pbti.v11.feed_variants import FeedVariant           # noqa: E402
from pbti.v11.trace_harness import TraceRun              # noqa: E402
from pbti.verifier import PBTIVerifier, VerifierConfig   # noqa: E402

DAY = 86_400_000
BASE_PARAMS = {"skew_max_ms": 5_000, "h_max_ms": 3_600_000, "retry_window_ms": 30_000,
               "rotation_grace_ms": 5_000, "max_seq_jump": 100_000, "epoch_drain_ms": 3_600_000,
               "gap_close_ms": 3_600_000, "on_revoked_buffered": "quarantine"}

CHANGES = ("none", "revoke_device_tcomp_after", "revoke_device_tcomp_before", "revoke_device_no_tcomp",
           "revoke_relay_tcomp_after", "revoke_relay_tcomp_before", "policy_removes_path", "device_deactivated",
           "relay_key_expires", "device_key_expires")

# R = released (authoritative at the end), X = refused or not releasable.  Stated before execution.
EXPECTED = {
    "B5-direct": {"none": "R", "revoke_device_tcomp_after": "R", "revoke_device_tcomp_before": "X",
                  "revoke_device_no_tcomp": "R", "revoke_relay_tcomp_after": "R", "revoke_relay_tcomp_before": "R",
                  "policy_removes_path": "R", "device_deactivated": "R", "relay_key_expires": "R",
                  "device_key_expires": "R"},
    "B5-RA": {c: ("R" if c == "none" else "X") for c in CHANGES},
    "B5-RT0": {c: ("R" if c in ("none", "relay_key_expires", "device_key_expires") else "X") for c in CHANGES},
    "PBTI-R": {c: ("R" if c == "none" else "X") for c in CHANGES},
}


def msg(t, mid, did, seq, value, prev, mode="live", ts=None):
    return {"t": t, "type": "msg", "id": mid, "did": did, "aid": "a-" + did, "ep": 0, "seq": seq, "prev_msg": prev,
            "value": value, "ts": t - 20 if ts is None else ts, "origin_key": "dk-" + did, "gateway": "g1",
            "relay_key": "wk-g1", "mode": mode, "tamper": None}


def trace(change: str, config: str) -> tuple[dict, str, int]:
    """Returns (trace, id of the held message under study, its seq)."""
    params = dict(BASE_PARAMS)
    keys = {"dk-d1": {"kind": "device", "owner": "d1", "nbf": 0, "exp": DAY},
            "dk-d2": {"kind": "device", "owner": "d2", "nbf": 0, "exp": DAY},
            "wk-g1": {"kind": "workload", "owner": "g1", "nbf": 0, "exp": DAY}}
    if change == "relay_key_expires":
        keys["wk-g1"]["exp"] = 12_000
    if change == "device_key_expires":
        keys["dk-d1"]["exp"] = 12_000
    ev = [msg(1_000, "m0", "d1", 0, 10, None), msg(2_000, "m1", "d1", 1, 11, "m0")]
    if config == "PBTI-R":
        params["h_max_ms"] = 5_000
        # seq 2 arrives 7 s after production (buffered): quarantined STALE_TS, releasable by review
        ev.append(msg(10_000, "held", "d1", 2, 12, "m1", mode="buffered", ts=3_000))
        held, held_seq, arrival = "held", 2, 10_000
    else:
        ev += [msg(3_000, "m2", "d1", 2, 12, "m1"), msg(3_050, "m2x", "d1", 2, 99, "m1"),  # equivocation: fork
               msg(10_000, "held", "d1", 3, 13, "m2")]
        held, held_seq, arrival = "held", 3, 10_000
    change_t = 20_000
    if change.startswith("revoke"):
        kid = "dk-d1" if "device" in change else "wk-g1"
        t_comp = None if change.endswith("no_tcomp") else (arrival + 5_000 if change.endswith("after") else arrival - 1_000)
        ev.append({"t": change_t, "type": "revoke", "key": kid, "t_comp": t_comp})
    elif change == "policy_removes_path":
        ev.append({"t": change_t, "type": "policy", "gateway": "g1", "relay": ["d2"]})
    elif change == "device_deactivated":
        ev.append({"t": change_t, "type": "deactivate", "did": "d1"})
    review_t = 70_000
    if config != "PBTI-R":
        # the reviewer first releases the corroborating predecessor case(s) if any, then the message under study
        ev.append({"t": review_t, "type": "review", "message": "held"})
    else:
        ev.append({"t": review_t, "type": "review", "message": "held"})
    return ({"params": params, "release_evidence": "discretionary",
             "devices": {"d1": {"asset": "a-d1", "signing": True}, "d2": {"asset": "a-d2", "signing": True}},
             "gateways": {"g1": {"relay": ["d1", "d2"]}}, "keys": keys, "events": ev, "end_t": 80_000},
            held, held_seq)


def factory(config):
    if config == "PBTI-R":
        return lambda t, p, v: PBTIVerifier(t, p, v, cfg=VerifierConfig())
    mode = {"B5-direct": "direct", "B5-RA": "readmit", "B5-RT0": "readmit_t0"}[config]
    return lambda t, p, v: FeedVariant(t, p, v, cfg=VerifierConfig(), release_mode=mode)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    cases = []
    for config in EXPECTED:
        for change in CHANGES:
            tr, held, seq = trace(change, config)
            run = TraceRun(tr, factory(config))
            out = run.run()
            released = any(x[0] == "d1" and x[2] == seq and x[3] == tr["events"][[e.get("id") for e in tr["events"]].index(held)]["value"]
                           for x in out["authoritative"])
            observed = "R" if released else "X"
            cases.append({"config": config, "change": change, "held_disposition": out["reasons"][held],
                          "review_outcome": next(iter(out["reviews"].values()), None), "observed": observed,
                          "expected": EXPECTED[config][change], "as_expected": observed == EXPECTED[config][change]})
    ok = sum(c["as_expected"] for c in cases)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps({"cases": cases, "as_expected": ok, "total": len(cases)}, indent=1))
    print(f"{ok}/{len(cases)} as expected")
    for c in cases:
        if not c["as_expected"]:
            print("  MISMATCH", c["config"], c["change"], c["held_disposition"], c["review_outcome"], c["observed"])


if __name__ == "__main__":
    main()
