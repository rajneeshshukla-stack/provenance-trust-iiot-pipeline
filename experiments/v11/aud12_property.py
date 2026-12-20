#!/usr/bin/env python3
"""AUD-12 property test on random traces: every authoritative statement must have been received at least once, before
it became authoritative, with both its keys valid.  Also counts authority the verifier grants that the specification oracle does not.

usage: python3 experiments/v11/aud12_property.py OUT.json [--n 20000] [--workers 4]
Uses the coverage-extended trace generator of the differential test (keys with late validity starts, swapped keys,
revocations, reviews).  Exit 0 if the property holds on every trace, 3 otherwise (a crash exits 1).
The random generator does not reach the AUD-12 release path (see aud12_exhaustive.py).
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import differential_oracle as D                  # noqa: E402
from pbti.envelope import pbti_parse             # noqa: E402
from pbti.v11.trace_harness import TraceRun      # noqa: E402

_ORACLE = None


def violations(v) -> list:
    """Authoritative statements none of whose receipts, before they became authoritative, happened with both keys
    valid.  (A retransmission after a key's validity start is a legitimate admission, so the first receipt alone does
    not decide.)"""
    receipts = {}
    for t, wd, tag in v.receipt_log:
        if not isinstance(tag, tuple):           # review entries carry tuples
            receipts.setdefault(wd, []).append(t)
    out = []
    for key, s in v.reg.slots.items():
        if not (v.is_authoritative(key, s) and s.obs_first is not None):
            continue
        for wd in s.versions.values():
            blob = v.store.get_blob("raw", wd) or v.store.get_blob("q", wd)
            obs, _, rel, _ = pbti_parse(blob)
            ks = {"origin": v.trust.key(obs["kid"]), "relay": v.trust.key(rel["wkid"])}
            nbf = max(k.nbf_ms for k in ks.values())
            if not any(nbf <= t <= s.t_first for t in receipts[wd]):
                out.append({"slot": list(key), "roles": [r for r, k in ks.items() if k.nbf_ms == nbf],
                            "receipts_ms": receipts[wd], "nbf_ms": nbf, "authoritative_from_ms": s.t_first})
    return out


def work(seed: int) -> tuple:
    global _ORACLE
    if _ORACLE is None:
        _ORACLE = D.load_oracle()
    D.EXTENDED = True
    tr = D.trace(seed)
    run = TraceRun(tr)
    impl = run.run()
    orc = _ORACLE.run(json.loads(json.dumps(tr)))
    extra = [x for x in impl["authoritative"] if x not in [list(y) for y in orc["authoritative"]]]
    return seed, violations(run.v), extra


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--n", type=int, default=20_000)
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    bad, extra_seeds = {}, []
    with mp.get_context("fork").Pool(a.workers) as pool:
        for seed, vio, extra in pool.imap_unordered(work, range(1, a.n + 1), chunksize=50):
            if vio:
                bad[seed] = vio
            if extra:
                extra_seeds.append(seed)
    res = {"traces": a.n, "generator": "extended", "traces_violating_property": len(bad),
           "violating_roles": sorted({r for v in bad.values() for x in v for r in x["roles"]}),
           "example": {str(s): bad[s] for s in sorted(bad)[:3]},
           "traces_with_authority_the_oracle_does_not_grant": len(extra_seeds),
           "extra_authority_seeds": sorted(extra_seeds)[:10]}
    Path(a.out).write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps(res))
    return 3 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
