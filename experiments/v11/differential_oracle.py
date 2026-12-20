#!/usr/bin/env python3
"""E11-13: differential testing of the PBTI verifier against the specification-derived oracle
(research/V11/oracle/spec_oracle.py, written from the specification documents only).

Random traces (seeded) with small parameters to reach the boundaries: equivocation, predecessor contradiction,
replays on the same and other paths, gaps and sequence jumps, epoch changes, stale/future timestamps, tampering,
expiring keys, revocations with and without compromise time, policy changes and reviewed releases.

Compared per trace: the disposition class of every message, every review outcome (RELEASED / REFUSED / NO_CASE) and
the final authoritative set.  Every discrepancy is recorded with a minimised trace for triage.

usage: python3 experiments/v11/differential_oracle.py --n 20000 --seed0 1 --out results/v11/E11-13_differential.json
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import multiprocessing as mp
import random
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from pbti.v11.trace_harness import TraceRun      # noqa: E402

# specification 1.1 with the reviewer-credential rule (spec_oracle_v3, updated from the specification alone by a third
# instance; v2 is the oracle of the AUD-12-only candidate); set PBTI_ORACLE to compare with another,
# e.g. spec_oracle.py (specification 1, the evaluated version)
ORACLE = Path(os.environ.get("PBTI_ORACLE") or ROOT / "research" / "V11" / "oracle" / "spec_oracle_v3.py")


def load_oracle():
    spec = importlib.util.spec_from_file_location("spec_oracle", ORACLE)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def gen(seed: int) -> dict:
    rng = random.Random(seed)
    gws = ["g1", "g2"][: rng.choice([1, 2, 2])]
    devices, home = {}, {}
    for i in range(1, rng.randint(2, 4) + 1):
        d = f"d{i}"
        devices[d] = {"asset": f"a{i}", "signing": rng.random() < 0.75}
        home[d] = rng.choice(gws)
    gateways = {g: {"relay": [d for d in devices if home[d] == g]} for g in gws}
    keys = {}
    for d, v in devices.items():
        if v["signing"]:
            keys[f"dk-{d}"] = {"kind": "device", "owner": d, "nbf": 0,
                               "exp": rng.choice([10 ** 9] * 5 + [rng.randrange(20_000, 60_000)])}
    for g in gws:
        keys[f"wk-{g}"] = {"kind": "workload", "owner": g, "nbf": 0,
                           "exp": rng.choice([10 ** 9] * 5 + [rng.randrange(20_000, 60_000)])}
    params = {"skew_max_ms": 1_000, "h_max_ms": rng.choice([5_000, 20_000]), "retry_window_ms": 3_000,
              "rotation_grace_ms": 2_000, "max_seq_jump": 5, "epoch_drain_ms": rng.choice([4_000, 30_000]),
              "gap_close_ms": rng.choice([6_000, 30_000]),
              "on_revoked_buffered": rng.choice(["quarantine", "quarantine", "reject"])}
    events, msgs, last = [], [], {}
    state = {d: [0, -1] for d in devices}          # epoch, last seq
    t, n = 1_000, rng.randint(8, 45)
    k = 0

    def new_id():
        nonlocal k
        k += 1
        return f"m{k}"

    def base_msg(d, ep, seq, prev, value, ts, gw=None, mode=None):
        gw = gw or home[d]
        signing = devices[d]["signing"]
        return {"t": t, "type": "msg", "id": new_id(), "did": d, "aid": devices[d]["asset"], "ep": ep, "seq": seq,
                "prev_msg": prev, "value": value, "ts": max(0, ts), "origin_key": f"dk-{d}" if signing else f"wk-{gw}",
                "gateway": gw, "relay_key": f"wk-{gw}", "mode": mode or rng.choice(["live", "live", "buffered"]),
                "tamper": None}
    for _ in range(n):
        t += rng.choice([1, 100, 500, 1_000, 1_000, 2_500, 7_000])
        d = rng.choice(list(devices))
        ep, seq = state[d]
        x = rng.random()
        if x < 0.45 or not msgs:                                  # production
            if rng.random() < 0.10:
                ep, seq = ep + 1, -1
            step = rng.choice([1] * 8 + [2, 3, 8])
            seq += step
            prev = last.get((d, ep, seq - 1)) if seq > 0 else None
            if seq > 0 and (prev is None or rng.random() < 0.05):
                prev = rng.choice([None] + [m["id"] for m in msgs]) if msgs else None
            ts = t - rng.choice([10, 10, 10, 200, 6_000, 25_000]) if rng.random() < 0.9 else t + rng.choice([500, 3_000])
            gw = home[d] if rng.random() > 0.05 else rng.choice(gws)
            e = base_msg(d, ep, seq, prev, rng.randrange(5), ts, gw=gw)
            state[d] = [ep, seq]
            last[(d, ep, seq)] = e["id"]
        elif x < 0.48 and any(q["seq"] > 1 for q in msgs):        # late fill of an earlier sequence number
            m = rng.choice([q for q in msgs if q["seq"] > 1])
            gap_seq = rng.randrange(1, m["seq"])
            e = base_msg(m["did"], m["ep"], gap_seq, last.get((m["did"], m["ep"], gap_seq - 1)), rng.randrange(5),
                         t - rng.choice([10, 200, 4_000]))
        elif x < 0.50 and msgs:                                   # successor naming some other version
            m = rng.choice(msgs)
            e = base_msg(m["did"], m["ep"], m["seq"] + 1,
                         rng.choice([q["id"] for q in msgs if q["did"] == m["did"]]), rng.randrange(5), t - 10)
        elif x < 0.55:                                            # equivocation / gap-fill
            m = rng.choice(msgs)
            e = dict(m, t=t, id=new_id(), value=m["value"] + rng.choice([1, 2]))
            if rng.random() < 0.3 and m["seq"] > 0:
                e["prev_msg"] = rng.choice([None] + [q["id"] for q in msgs])
        elif x < 0.65:                                            # replay on the same path
            e = dict(rng.choice(msgs), t=t, id=new_id(), tamper=None)
        elif x < 0.69:                                            # same statement relayed by another gateway
            m = rng.choice(msgs)
            g = rng.choice(gws)
            e = dict(m, t=t, id=new_id(), gateway=g, relay_key=f"wk-{g}", tamper=None,
                     origin_key=m["origin_key"] if devices[m["did"]]["signing"] else f"wk-{g}")
        elif x < 0.73:                                            # tampering
            e = dict(rng.choice(msgs), t=t, id=new_id(), tamper=rng.choice(["origin_sig", "relay_sig", "binding"]))
        elif x < 0.78:
            kid = rng.choice(list(keys))
            events.append({"t": t, "type": "revoke", "key": kid,
                           "t_comp": rng.choice([None, max(0, t - rng.randrange(0, 20_000))])})
            continue
        elif x < 0.81:
            g = rng.choice(gws)
            relay = [d2 for d2 in devices if home[d2] == g and rng.random() < 0.6]
            events.append({"t": t, "type": "policy", "gateway": g, "relay": relay})
            continue
        else:
            m = rng.choice(msgs)
            events.append({"t": t, "type": "review", "message": m["id"]})
            continue
        events.append(e)
        msgs.append(e)
    return {"params": params, "release_evidence": rng.choice(["discretionary", "discretionary", "none"]),
            "devices": devices, "gateways": gateways, "keys": keys, "events": events,
            "end_t": t + rng.choice([1_000, 10_000, 40_000])}


EXTENDED = False   # set by --extended (before the pool forks); the base generator is unchanged when False


def extend(tr: dict, seed: int) -> dict:
    """Coverage extension found necessary by mutation testing: keys not yet valid, a device key used for another
    device, and a relay key of the other gateway.  A separate random stream, so base traces are reproducible."""
    rng = random.Random(seed ^ 0x5EED)
    for k in tr["keys"].values():
        if rng.random() < 0.20:
            k["nbf"] = rng.randrange(1_000, 25_000)
    dkeys = [kid for kid, k in tr["keys"].items() if k["kind"] == "device"]
    wkeys = [kid for kid, k in tr["keys"].items() if k["kind"] == "workload"]
    for e in tr["events"]:
        if e["type"] != "msg":
            continue
        x = rng.random()
        if x < 0.05 and len(dkeys) > 1 and e["origin_key"] in dkeys:
            e["origin_key"] = rng.choice([k for k in dkeys if k != e["origin_key"]])
        elif x < 0.08 and len(wkeys) > 1:
            e["relay_key"] = rng.choice([k for k in wkeys if k != e["relay_key"]])
    # AUD-14 (Amendment 06): the reviewer's credential may not be valid at some review times, with bounds on review times
    rts = [e["t"] for e in tr["events"] if e["type"] == "review"]
    if rts and rng.random() < 0.30:
        rt = rng.choice(rts)
        mode = rng.choice(["not_yet", "expired", "nbf_equal", "exp_equal", "window"])
        w = {"nbf": -60_000, "exp": 10 ** 9}
        if mode == "not_yet":
            w["nbf"] = rt + rng.randrange(1, 15_000)
        elif mode == "expired":
            w["exp"] = rt - rng.randrange(1, 15_000)
        elif mode == "nbf_equal":
            w["nbf"] = rt
        elif mode == "exp_equal":
            w["exp"] = rt
        else:
            lo, hi = sorted(rng.choices(rts, k=2))
            w = {"nbf": lo, "exp": hi}
        tr["reviewer"] = w
    return tr


def trace(seed: int) -> dict:
    tr = gen(seed)
    return extend(tr, seed) if EXTENDED else tr


def norm_review(v: str) -> str:
    return v.split(":")[0]


def compare(tr: dict, oracle, factory=None) -> dict:
    impl = TraceRun(tr, factory).run()
    orc = oracle.run(json.loads(json.dumps(tr)))
    diff = {}
    d = {m: (impl["dispositions"][m], orc["dispositions"].get(m)) for m in impl["dispositions"]
         if impl["dispositions"][m] != orc["dispositions"].get(m)}
    if d:
        diff["dispositions"] = {m: [a, b, impl["reasons"][m], orc.get("reasons", {}).get(m)] for m, (a, b) in d.items()}
    r = {i: (norm_review(v), norm_review(orc["reviews"].get(i, "missing"))) for i, v in impl["reviews"].items()}
    r = {i: list(v) + [impl["reviews"][i]] for i, v in r.items() if v[0] != v[1]}
    if r:
        diff["reviews"] = r
    a = sorted(map(list, impl["authoritative"]))
    b = sorted(map(list, orc["authoritative"]))
    if a != b:
        diff["authoritative"] = {"impl_only": [x for x in a if x not in b], "oracle_only": [x for x in b if x not in a]}
    return diff


def minimise(tr: dict, oracle, kind: str) -> dict:
    """Greedy delta-debugging: drop events while the same kind of discrepancy remains."""
    events = list(tr["events"])
    i = len(events) - 1
    while i >= 0:
        trial = events[:i] + events[i + 1:]
        ids = {e["id"] for e in trial if e["type"] == "msg"}
        if any((e["type"] == "review" and e["message"] not in ids) or
               (e["type"] == "msg" and e["prev_msg"] is not None and e["prev_msg"] not in ids) for e in trial):
            i -= 1
            continue
        try:
            if kind in compare(dict(tr, events=trial), oracle):
                events = trial
        except Exception:  # noqa: BLE001
            pass
        i -= 1
    return dict(tr, events=events)


_ORACLE = None


def work(seed: int):
    global _ORACLE
    _ORACLE = _ORACLE or load_oracle()
    tr = trace(seed)
    try:
        diff = compare(tr, _ORACLE)
        impl = TraceRun(tr).run()
        cov = Counter(impl["dispositions"].values()) + Counter("review:" + norm_review(v) for v in impl["reviews"].values()) \
            + Counter("why:" + w.split(":")[0] for w in impl["reasons"].values()) \
            + Counter({"reviewer-window-traces": 1} if tr.get("reviewer") else {}) \
            + Counter("review-refused-invalid-reviewer-credential" for v in impl["reviews"].values()
                      if v == "REFUSED:INVALID_REVIEWER_CREDENTIAL")
    except Exception as e:  # noqa: BLE001
        return seed, {"error": repr(e)}, Counter()
    return seed, diff, cov


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20_000)
    ap.add_argument("--seed0", type=int, default=1)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", required=True)
    ap.add_argument("--extended", action="store_true", help="add the coverage extension (see extend())")
    a = ap.parse_args()
    global EXTENDED
    EXTENDED = a.extended
    coverage, kinds, examples, errors = Counter(), Counter(), {}, []
    n_diff = 0
    review_only = 0
    oracle = load_oracle()
    with mp.get_context("fork").Pool(a.workers) as pool:
        for seed, diff, cov in pool.imap_unordered(work, range(a.seed0, a.seed0 + a.n), chunksize=50):
            coverage += cov
            if "error" in diff:
                errors.append({"seed": seed, "error": diff["error"]})
                continue
            if diff:
                n_diff += 1
                first_kinds = {(v[0], v[1], str(v[2]).split(":")[0], str(v[3]).split(":")[0])
                               for v in diff.get("dispositions", {}).values()}
                if "reviews" in diff and not first_kinds:
                    review_only += 1
                for k, v in diff.items():
                    sig = k
                    if k == "dispositions":
                        first = sorted(v.values(), key=str)[0]
                        sig = f"disposition {first[0]}({str(first[2]).split(':')[0]}) vs {first[1]}({str(first[3]).split(':')[0]})"
                    kinds[sig] += 1
                    if sig not in examples:
                        examples[sig] = {"seed": seed, "key": k}
    for sig, ex in list(examples.items())[:40]:
        tr = minimise(trace(ex["seed"]), oracle, ex["key"])
        examples[sig] = {**ex, "minimal_trace": tr, "diff": compare(tr, oracle)}
    res = {"traces": a.n, "seed0": a.seed0, "extended": EXTENDED,"traces_with_discrepancy": n_diff, "traces_with_review_only_discrepancy": review_only, "discrepancy_signatures": dict(kinds),
           "errors": errors[:20], "n_errors": len(errors), "coverage": dict(coverage.most_common()), "examples": examples}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1))
    print(f"traces {a.n} discrepant {n_diff} review-only {review_only} errors {len(errors)}")
    for k, v in kinds.most_common(15):
        print(f"  {v:6} {k}")


if __name__ == "__main__":
    main()
