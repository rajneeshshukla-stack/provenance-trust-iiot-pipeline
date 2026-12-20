#!/usr/bin/env python3
"""E11-13 (second part): mutation testing of the differential check.  Each mutant is one injected defect in the PBTI
verifier; it is *killed* if on some random trace the specification oracle disagrees with the mutant in a way it does
not disagree with the unmutated verifier (so the known credential-check-order difference never counts).  A surviving
mutant marks behaviour the random traces do not exercise or the compared observables (disposition class, review
outcome, final authoritative set) cannot show.

usage: python3 experiments/v11/mutation_oracle.py --n 3000 --workers 6 --out results/v11/E11-13_mutation.json
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import differential_oracle as D                                  # noqa: E402
from pbti import verifier as V                                    # noqa: E402

SOURCE = Path(V.__file__).read_text(encoding="utf-8")

# (id, description, old, new): every `old` must occur exactly once in verifier.py
SOURCE_MUTANTS = [
    ("retry-window-boundary", "retry window '<=' -> '<'",
     't - slot.t_first <= params["retry_window_ms"]', 't - slot.t_first < params["retry_window_ms"]'),
    ("grace-boundary", "rotation grace '<=' -> '<'",
     'if t - info.exp_ms <= params["rotation_grace_ms"]:', 'if t - info.exp_ms < params["rotation_grace_ms"]:'),
    ("not-yet-valid-off", "key validity start not checked", "if t < info.nbf_ms:", "if False:"),
    ("future-boundary", "future-timestamp bound '>' -> '>='",
     'if obs["ts"] > t + params["skew_max_ms"]:', 'if obs["ts"] >= t + params["skew_max_ms"]:'),
    ("horizon-boundary", "admission horizon '>' -> '>='",
     'if t - obs["ts"] > params["h_max_ms"] and "STALE_TS" not in waive:',
     'if t - obs["ts"] >= params["h_max_ms"] and "STALE_TS" not in waive:'),
    ("seq-jump-boundary", "sequence-jump bound '>' -> '>='",
     'if seq > hw + params["max_seq_jump"]:', 'if seq >= hw + params["max_seq_jump"]:'),
    ("epoch-drain-boundary", "epoch drain '>' -> '>='",
     't - stream.epochs[stream.max_ep].t_open > params["epoch_drain_ms"]',
     't - stream.epochs[stream.max_ep].t_open >= params["epoch_drain_ms"]'),
    ("taint-boundary", "taint commit time '>=' -> '>'", "s.t_first >= rev.t_comp_ms", "s.t_first > rev.t_comp_ms"),
    ("no-taint", "retroactive taint never applied",
     "if self.ab.no_revocation or rev.t_comp_ms is None:", "if True:"),
    ("precompromise-boundary", "release condition ts '<' -> '<='",
     'return obs["ts"] < rev.t_comp_ms', 'return obs["ts"] <= rev.t_comp_ms'),
    ("release-waives-all", "a release waives every quarantine reason",
     'waive=frozenset({case["reason"]})',
     'waive=frozenset({case["reason"], "STALE_TS", "STALE_SLOT", "STALE_EPOCH", "REVOKED_BUFFERED"})'),
    ("relay-revocation-ignored", "relay-key revocation not checked",
     "for info in ((kd,) if self.ab.no_relay_sig else (kd, kw)):\n                rev = self.trust.status(info.kid, t)",
     "for info in (kd,):\n                rev = self.trust.status(info.kid, t)"),
    ("relay-expiry-ignored", "relay-key validity not checked",
     ["for info in ((kd,) if self.ab.no_relay_sig else (kd, kw)):\n            if t < info.nbf_ms:",
      "for info in ((kd,) if self.ab.no_relay_sig else (kd, kw)):\n            if t > info.exp_ms:"],
     ["for info in (kd,):\n            if t < info.nbf_ms:", "for info in (kd,):\n            if t > info.exp_ms:"]),
    ("aud12-reintroduced", "validity start judged after revocation (the AUD-12 defect)",
     ["        for info in ((kd,) if self.ab.no_relay_sig else (kd, kw)):\n            if t < info.nbf_ms:\n"
      "                return self._finish(ev, wire, REJECT, \"KEY_NOT_YET_VALID:\" + info.kind)\n",
      "            if t > info.exp_ms:\n"],
     ["", "            if t < info.nbf_ms:\n                return self._finish(ev, wire, REJECT, \"KEY_NOT_YET_VALID:\""
          " + info.kind)\n            if t > info.exp_ms:\n"]),
    ("revoked-buffered-policy", "policy 'reject' for buffered revoked data ignored",
     'params["on_revoked_buffered"] == "quarantine"', "True"),
    ("gap-never-closes", "gaps are never closed",
     'n = es.close_old_gaps(t, params["gap_close_ms"])', "n = 0"),
    ("stale-slot-off", "arrivals in a closed gap accepted",
     'if es is not None and es.in_closed(seq) and (slot is None or not slot.versions) and "STALE_SLOT" not in waive:',
     "if False:"),
    ("taint-ignored-authority", "tainted data stay authoritative",
     "return s.state() == COMMITTED and not s.tainted", "return s.state() == COMMITTED"),
    ("max-epoch-not-updated", "highest epoch never advances",
     "stream.max_ep = ep", "pass"),
    ("policy-not-enforced", "policy decision ignored", "if not permit:", "if False:"),
    ("key-subject-unchecked", "device key may sign for another device",
     "if kd.subject != did:", "if False:"),
    ("relay-subject-unchecked", "relay key need not belong to the relaying workload",
     'if kw.kind != "workload" or kw.subject != wid:', "if False:"),
    ("observation-signature-off", "origin signature not verified",
     "if not verify(kd.pk, DOMAIN_OBS, cb_obs, osig):", "if False:"),
    ("relay-binding-off", "relay statement not bound to the observation",
     'if rel["odig"] != b64u(sha256(cb_obs + osig)):', "if False:"),
    # AUD-14 (Amendment 06): the reviewer credential's validity window at the decision time
    ("reviewer-window-unchecked", "reviewer credential window not checked (the AUD-14 gap)",
     "elif t < info.nbf_ms or t > info.exp_ms:", "elif False:"),
    ("reviewer-start-ignored", "reviewer credential validity start not checked",
     "elif t < info.nbf_ms or t > info.exp_ms:", "elif t > info.exp_ms:"),
    ("reviewer-end-ignored", "reviewer credential validity end not checked",
     "elif t < info.nbf_ms or t > info.exp_ms:", "elif t < info.nbf_ms:"),
    ("reviewer-start-boundary", "reviewer validity start '<' -> '<='",
     "elif t < info.nbf_ms or t > info.exp_ms:", "elif t <= info.nbf_ms or t > info.exp_ms:"),
    ("reviewer-end-boundary", "reviewer validity end '>' -> '>='",
     "elif t < info.nbf_ms or t > info.exp_ms:", "elif t < info.nbf_ms or t >= info.exp_ms:"),
]
ABLATION_MUTANTS = [
    ("ablation-" + name, f"verifier ablation switch {name}", name) for name in
    ("no_relay_sig", "no_obs_sig", "no_revocation", "no_quarantine", "no_staleness", "no_prev_link", "no_conflict",
     "edge_event_id", "static_policy")
]


def build(mid: str, old, new):
    """`old` and `new` are one replacement or two parallel lists of replacements."""
    source = SOURCE
    for o, n in (zip(old, new) if isinstance(old, list) else [(old, new)]):
        if source.count(o) != 1:
            raise SystemExit(f"mutant {mid}: expected one match of {o!r}, found {source.count(o)}")
        source = source.replace(o, n)
    name = "pbti._mutant_" + mid.replace("-", "_")
    mod = types.ModuleType(name)
    mod.__package__, mod.__file__ = "pbti", V.__file__
    sys.modules[name] = mod
    exec(compile(source, name, "exec"), mod.__dict__)
    return lambda t, p, v: mod.PBTIVerifier(t, p, v, cfg=mod.VerifierConfig())


def factories() -> list:
    out = [(mid, desc, build(mid, old, new)) for mid, desc, old, new in SOURCE_MUTANTS]
    for mid, desc, flag in ABLATION_MUTANTS:
        ab = V.Ablation(**{flag: True})
        out.append((mid, desc, lambda t, p, v, ab=ab: V.PBTIVerifier(t, p, v, cfg=V.VerifierConfig(), ablation=ab)))
    return out


_STATE = None


def work(seed: int):
    global _STATE
    if _STATE is None:
        _STATE = (D.load_oracle(), factories())
    oracle, muts = _STATE
    tr = D.trace(seed)
    base = D.compare(tr, oracle)
    killed = {}
    for mid, _, fac in muts:
        try:
            diff = D.compare(tr, oracle, fac)
        except Exception as e:  # noqa: BLE001  (a crashing mutant is detected)
            killed[mid] = "error:" + type(e).__name__
            continue
        if diff and diff != base:
            killed[mid] = ",".join(sorted(diff))
    return seed, killed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=3000)
    ap.add_argument("--seed0", type=int, default=1)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", required=True)
    ap.add_argument("--extended", action="store_true")
    a = ap.parse_args()
    D.EXTENDED = a.extended                                      # before the pool forks
    muts = factories()                                           # fails early if a mutant no longer applies
    count = {mid: 0 for mid, _, _ in muts}
    first: dict = {}
    with mp.get_context("fork").Pool(a.workers) as pool:
        for seed, killed in pool.imap_unordered(work, range(a.seed0, a.seed0 + a.n), chunksize=25):
            for mid, how in killed.items():
                count[mid] += 1
                if mid not in first or seed < first[mid][0]:
                    first[mid] = (seed, how)
    res = {"traces": a.n, "seed0": a.seed0, "extended": a.extended, "mutants": len(muts),"killed": sum(c > 0 for c in count.values()),
           "results": [{"id": mid, "defect": desc, "traces_detecting": count[mid],
                        "first_seed": first.get(mid, (None, None))[0], "first_evidence": first.get(mid, (None, None))[1]}
                       for mid, desc, _ in muts]}
    res["score"] = res["killed"] / res["mutants"]
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1))
    print(f"killed {res['killed']}/{res['mutants']}")
    for r in res["results"]:
        print(f"  {r['traces_detecting']:5d}  {r['id']}: {r['defect']}")


if __name__ == "__main__":
    main()
