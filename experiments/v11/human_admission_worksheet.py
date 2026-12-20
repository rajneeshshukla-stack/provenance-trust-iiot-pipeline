#!/usr/bin/env python3
"""R2-4, author step: a worksheet of admission and authority-transition cases, without expected or observed outcomes,
and a scorer that runs each case on the verifier and compares it with the authors' hand-derived answers.

usage: python3 experiments/v11/human_admission_worksheet.py write OUT.csv
       python3 experiments/v11/human_admission_worksheet.py score FILLED.csv
No outcome is stored in this file or in the worksheet; `score` computes them when it runs.
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from pbti.v11.trace_harness import TraceRun            # noqa: E402

PARAMS = {"skew_max_ms": 1_000, "h_max_ms": 20_000, "retry_window_ms": 3_000, "rotation_grace_ms": 2_000,
          "max_seq_jump": 5, "epoch_drain_ms": 30_000, "gap_close_ms": 30_000, "on_revoked_buffered": "quarantine"}
DEVICES = {"d1": {"asset": "a1", "signing": True}, "d2": {"asset": "a2", "signing": True},
           "d3": {"asset": "a3", "signing": False}}
GATEWAYS = {"g1": {"relay": ["d1", "d3"]}, "g2": {"relay": ["d2"]}}
DAY = 86_400_000


def keys(**override) -> dict:
    base = {"dk-d1": {"kind": "device", "owner": "d1"}, "dk-d2": {"kind": "device", "owner": "d2"},
            "wk-g1": {"kind": "workload", "owner": "g1"}, "wk-g2": {"kind": "workload", "owner": "g2"}}
    for kid, k in base.items():
        k.update(nbf=0, exp=DAY)
        k.update(override.get(kid.replace("-", "_"), {}))
    return base


def m(t, mid, seq=0, prev=None, value=1, did="d1", ts=None, ep=0, key=None, gw="g1", relay=None, mode="live",
      tamper=None):
    origin = key or ("wk-g1" if did == "d3" else f"dk-{did}")
    return {"t": t, "type": "msg", "id": mid, "did": did, "aid": DEVICES[did]["asset"], "ep": ep, "seq": seq,
            "prev_msg": prev, "value": value, "ts": t - 100 if ts is None else ts, "origin_key": origin,
            "gateway": gw, "relay_key": relay or f"wk-{gw}", "mode": mode, "tamper": tamper}


def revoke(t, key, t_comp):
    return {"t": t, "type": "revoke", "key": key, "t_comp": t_comp}


def review(t, mid):
    return {"t": t, "type": "review", "message": mid}


def deactivate(t, did):
    return {"t": t, "type": "deactivate", "did": did}


def policy(t, gw, relay):
    return {"t": t, "type": "policy", "gateway": gw, "relay": relay}


# (title, keys, events, message whose disposition is asked, message whose observation's authority is asked)
CASES = [
    ("Signed live reading", keys(), [m(1000, "x")], "x", "x"),
    ("Device signature altered in transit", keys(), [m(1000, "x", tamper="origin_sig")], "x", "x"),
    ("Gateway signature altered in transit", keys(), [m(1000, "x", tamper="relay_sig")], "x", "x"),
    ("Gateway statement refers to a different observation", keys(), [m(1000, "x", tamper="binding")], "x", "x"),
    ("Reading of d1 signed with d2's device key", keys(), [m(1000, "x", key="dk-d2")], "x", "x"),
    ("Gateway g1's message signed with g2's gateway key", keys(), [m(1000, "x", relay="wk-g2")], "x", "x"),
    ("Gateway g2 relays device d1, which the policy does not list for g2", keys(), [m(1000, "x", gw="g2")], "x", "x"),
    ("Device deactivated, then sends", keys(), [deactivate(500, "d1"), m(1000, "x")], "x", "x"),
    ("Path removed after an earlier reading", keys(),
     [m(1000, "a"), policy(2000, "g1", ["d3"]), m(3000, "x", seq=1, prev="a")], "x", "a"),
    ("Device key not valid until 5 s, reading received at 3 s", keys(dk_d1={"nbf": 5000}), [m(3000, "x")], "x", "x"),
    ("Gateway key not valid until 5 s, message received at 3 s", keys(wk_g1={"nbf": 5000}), [m(3000, "x")], "x", "x"),
    ("Device key expired at 5 s, received at 6 s", keys(dk_d1={"exp": 5000}), [m(6000, "x")], "x", "x"),
    ("Device key expired at 5 s, received at 8 s", keys(dk_d1={"exp": 5000}), [m(8000, "x")], "x", "x"),
    ("Device key revoked, live reading", keys(), [revoke(2000, "dk-d1", 1500), m(3000, "x", ts=2500)], "x", "x"),
    ("Device key revoked, buffered reading, no review", keys(),
     [revoke(2000, "dk-d1", 1500), m(3000, "x", ts=1000, mode="buffered")], "x", "x"),
    ("Gateway key revoked, buffered reading dated before the compromise, reviewed at 6 s", keys(),
     [revoke(2000, "wk-g1", 1500), m(3000, "x", ts=1000, mode="buffered"), review(6000, "x")], "x", "x"),
    ("Gateway key revoked, buffered reading dated after the compromise, reviewed at 6 s", keys(),
     [revoke(2000, "wk-g1", 1500), m(3000, "x", ts=1800, mode="buffered"), review(6000, "x")], "x", "x"),
    ("Device key revoked after a reading; compromise dated before it", keys(),
     [m(1000, "x"), revoke(2000, "dk-d1", 500)], "x", "x"),
    ("Gateway key revoked after a reading; compromise dated before it", keys(),
     [m(1000, "x"), revoke(2000, "wk-g1", 500)], "x", "x"),
    ("Reading dated 3 s in the future", keys(), [m(1000, "x", ts=4000)], "x", "x"),
    ("Buffered reading 25 s old", keys(), [m(30000, "x", ts=5000, mode="buffered")], "x", "x"),
    ("Same message received again after 1 s", keys(),
     [m(1000, "a"), dict(m(2000, "x"), ts=900)], "x", "a"),
    ("Same message received again after 10 s", keys(),
     [m(1000, "a"), dict(m(11000, "x"), ts=900)], "x", "a"),
    ("Two different readings for the same identity", keys(),
     [m(1000, "a", value=1), m(1500, "x", value=2)], "x", "a"),
    ("Next reading names a predecessor that was never accepted", keys(),
     [m(1000, "a", value=1), m(1100, "b", value=2, tamper="origin_sig"), m(2000, "x", seq=1, prev="b")], "x", "a"),
    ("Sequence number 10 after 0 (jump limit 5)", keys(), [m(1000, "a"), m(2000, "x", seq=10)], "x", "x"),
    ("Old epoch 40 s after a new epoch opened", keys(),
     [m(1000, "a", ep=1), m(41000, "x", seq=1, ep=0)], "x", "x"),
    ("Missing sequence number, dated just before it arrives, 35 s after its successor", keys(),
     [m(1000, "a"), m(2000, "b", seq=2), m(37000, "x", seq=1, prev="a", ts=36800)], "x", "x"),
    ("Successor arrives before its predecessor", keys(),
     [m(2000, "b", seq=2, prev="x"), m(3000, "x", seq=1, prev="a"), m(1000, "a")], "x", "x"),
    ("Gateway-attested legacy device reading", keys(), [m(1000, "x", did="d3")], "x", "x"),
    ("Gateway key revoked; device key not valid until 10 s; buffered; reviewed at 12 s", keys(dk_d1={"nbf": 10000}),
     [revoke(2000, "wk-g1", 1500), m(3000, "x", ts=1000, mode="buffered"), review(12000, "x")], "x", "x"),
    ("Device key revoked; gateway key not valid until 10 s; buffered; reviewed at 12 s", keys(wk_g1={"nbf": 10000}),
     [revoke(2000, "dk-d1", 1500), m(3000, "x", ts=1000, mode="buffered"), review(12000, "x")], "x", "x"),
]


def trace(keys_, events) -> dict:
    ev = sorted(events, key=lambda e: e["t"])
    return {"params": PARAMS, "release_evidence": "discretionary", "devices": DEVICES, "gateways": GATEWAYS,
            "keys": keys_, "events": ev, "end_t": max(e["t"] for e in ev) + 5000}


def describe(events) -> str:
    out = []
    for e in sorted(events, key=lambda e: e["t"]):
        s = f"{e['t'] / 1000:g}s "
        if e["type"] == "msg":
            extra = {"origin_sig": ", device signature altered", "relay_sig": ", gateway signature altered",
                     "binding": ", gateway statement over another observation"}.get(e["tamper"], "")
            s += (f"{e['mode']} message {e['id']}: {e['did']} epoch {e['ep']} seq {e['seq']} value {e['value']} "
                  f"(dated {e['ts'] / 1000:g}s, predecessor {e['prev_msg'] or '-'}, signed {e['origin_key']}, relayed by "
                  f"{e['gateway']} with {e['relay_key']}{extra})")
        elif e["type"] == "revoke":
            s += f"key {e['key']} revoked, compromise time {e['t_comp'] / 1000:g}s"
        elif e["type"] == "review":
            s += f"authorized reviewer releases message {e['message']}"
        elif e["type"] == "policy":
            s += f"policy change: gateway {e['gateway']} may now relay only {', '.join(e['relay'])}"
        else:
            s += f"device {e['did']} deactivated"
        out.append(s)
    return "; ".join(out)


def changed_keys(keys_) -> str:
    out = [f"{kid}: valid {k['nbf'] / 1000:g}s to {'1 day' if k['exp'] == DAY else str(k['exp'] / 1000) + 's'}"
           for kid, k in keys_.items() if k["nbf"] != 0 or k["exp"] != DAY]
    return "; ".join(out) or "all keys valid for the whole run"


def run_case(i: int) -> tuple:
    title, ks, events, ask_disp, ask_auth = CASES[i]
    r = TraceRun(trace(ks, events)).run()
    target = next(e for e in events if e.get("id") == ask_auth)
    auth = any(x[0] == target["did"] and x[1] == target["ep"] and x[2] == target["seq"] and x[3] == target["value"]
               for x in r["authoritative"])
    return r["dispositions"][ask_disp], "Y" if auth else "N"


def main() -> int:
    mode, path = sys.argv[1], Path(sys.argv[2])
    if mode == "write":
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["case", "title", "keys", "events", "question", "your_disposition", "your_authoritative",
                        "rule_applied", "notes"])
            for i, (title, ks, events, ask_disp, ask_auth) in enumerate(CASES, 1):
                q = (f"Disposition of message {ask_disp} at receipt (ACCEPT/DUPLICATE/CONFLICT/QUARANTINE/REJECT); is "
                     f"the observation of message {ask_auth} authoritative at the end (Y/N)?")
                w.writerow([f"A{i:02d}", title, changed_keys(ks), describe(events), q, "", "", "", ""])
        print(f"{path}: {len(CASES)} cases; no expected or observed outcome included")
        return 0
    rows = list(csv.DictReader(open(path, newline="", encoding="utf-8-sig")))
    done = [r for r in rows if r["your_disposition"].strip() and r["your_authoritative"].strip()]
    diff = []
    for r in done:
        disp, auth = run_case(int(r["case"][1:]) - 1)
        if (r["your_disposition"].strip().upper(), r["your_authoritative"].strip().upper()[:1]) != (disp, auth):
            diff.append((r["case"], r["your_disposition"].strip().upper(), r["your_authoritative"].strip().upper(),
                         disp, auth))
    print(f"answered {len(done)} of {len(rows)}; disagreements with the implementation: {len(diff)}")
    for c, yd, ya, d, a in diff:
        print(f"  {c}: you {yd}/{ya}, implementation {d}/{a}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
