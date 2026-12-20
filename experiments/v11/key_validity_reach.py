#!/usr/bin/env python3
"""AMENDMENT_04: can any evaluated scenario reach the AUD-12 case?  Count, over one seed of every cell of every
campaign (the revalidation sample), the receipts whose origin or relay key is not yet valid when they arrive.

usage: python3 experiments/v11/key_validity_reach.py OUT.json [--workers N] [--campaigns E11-01,...]
The frozen verifier is not changed: ``PBTIVerifier.ingest`` is wrapped, and the wrapped call is delegated unchanged.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "experiments"))
sys.path.insert(0, str(HERE))

import run_v11                                   # noqa: E402
from pbti.v11 import fastcanon                   # noqa: E402
from pbti.verifier import PBTIVerifier           # noqa: E402  (every arm of the campaigns derives from it)
from pbti.envelope import pbti_parse             # noqa: E402

CAMPAIGNS = ("E11-01", "E11-01R", "E11-02", "E11-03", "E11-05", "E11-08", "E11-09", "E11-10")
COUNT = {"ingest": 0, "not_yet_valid": 0}
_original = PBTIVerifier.ingest


def counting_ingest(self, wire, t, *args, **kwargs):
    COUNT["ingest"] += 1
    try:
        obs, _, rel, _ = pbti_parse(wire)
        for kid in (obs.get("kid"), rel.get("wkid")):
            info = self.trust.key(kid) if kid is not None else None
            if info is not None and t < info.nbf_ms:
                COUNT["not_yet_valid"] += 1
                break
    except Exception:                            # malformed wires are rejected by the verifier itself
        pass
    return _original(self, wire, t, *args, **kwargs)


def job(spec: dict) -> dict:
    COUNT.update(ingest=0, not_yet_valid=0)
    r = run_v11.job(spec)
    return {"campaign": spec["campaign"], "scenario": spec["scenario"], "arm": spec["arm"], "variant": spec["variant"],
            "error": r.get("error"), "dispositions_not_yet_valid": sum(
                v for k, v in (r.get("dispositions") or {}).items() if "KEY_NOT_YET_VALID" in k), **COUNT}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--campaigns", default=",".join(CAMPAIGNS))
    a = ap.parse_args()
    fastcanon.install()
    PBTIVerifier.ingest = counting_ingest
    specs = []
    for c in a.campaigns.split(","):
        conf = json.loads((HERE / "configs" / f"{c}.json").read_text())
        specs += [dict(s, audit=False) for s in run_v11.expand(conf, seeds_n=1)]      # the audit re-verifies only
    with mp.get_context("fork").Pool(a.workers, maxtasksperchild=16) as pool:
        rows = pool.map(job, specs, chunksize=1)
    out = {"campaigns": a.campaigns, "runs": len(rows), "errors": sum(r["error"] is not None for r in rows),
           "ingest_calls": sum(r["ingest"] for r in rows),
           "runs_without_ingest_calls": [f"{r['campaign']} {r['scenario']} {r['arm']}" for r in rows if not r["ingest"]],
           "receipts_key_not_yet_valid": sum(r["not_yet_valid"] for r in rows),
           "dispositions_key_not_yet_valid": sum(r["dispositions_not_yet_valid"] for r in rows)}
    Path(a.out).write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out))
    return 0 if not out["errors"] else 1


if __name__ == "__main__":
    sys.exit(main())
