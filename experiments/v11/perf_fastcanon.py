#!/usr/bin/env python3
"""E11-11p (AMENDMENT_02 section 6; optimization investigation, secondary): closed-loop and component measurements
with the reference canonicalizer and the byte-identical fast one (src/pbti/v11/fastcanon.py), for B2, B3 and PBTI
alike.  Paired: for every repetition and system both variants run back to back in random order, each in a fresh forked
process.  Before anything is reported, one paired run per system must give identical dispositions and identical stored
inputs, evidence and state (checkpoint signatures excluded), or the script fails.

usage: python3 experiments/v11/perf_fastcanon.py --out results/v11/perf_disk/fastcanon.jsonl --reps 5 --comp-reps 3
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import random
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import env_preflight                 # noqa: E402
import perf_ab                       # noqa: E402
import perf_durable as pd            # noqa: E402
from gc_equivalence import digest_db  # noqa: E402
from pbti.v11 import fastcanon       # noqa: E402

SYSTEMS = ("B2", "B3", "PBTI")
VARIANTS = ("reference", "fast")


def with_variant(variant, fn, *args):
    if variant == "fast":
        fastcanon.install()
    r = fn(*args)
    r["canonicalizer"] = variant
    return r


def stored(system, stream, path) -> dict:
    topo, trust, policy, vkeys, msgs = stream
    sysobj, store = pd.make(system, trust, policy, vkeys, path)
    for i, (t, g, wire) in enumerate(msgs):
        sysobj.ingest(wire, t, pd.meta_for(topo, g, i))
        if (i + 1) % 200 == 0:
            store.flush()
    sysobj.finalize(msgs[-1][0] + 1_000)
    store.flush()
    counts = dict(sysobj.counts)
    store.close()
    d = digest_db(path)
    for f in (path, path + "-wal", path + "-shm"):
        if os.path.exists(f):
            os.remove(f)
    return {"dispositions": counts, "tables": d}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--comp-reps", type=int, default=3)
    ap.add_argument("--n", type=int, default=20_000)
    ap.add_argument("--batch", type=int, default=200)
    a = ap.parse_args()
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="pbti-fc-")
    env_preflight.require_disk_backed(tmp)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"host": pd.host(), "args": vars(a), "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                             "env": env_preflight.env_record(tmp, ROOT)}) + "\n")

        def emit(r):
            fh.write(json.dumps(r) + "\n")
            fh.flush()

        for system in SYSTEMS:                                       # functional equivalence first
            stream = pd.encode_stream(system, a.n, 2)
            res = {v: perf_ab.in_child(with_variant, v, stored, system, stream, os.path.join(tmp, f"eq-{system}-{v}.db"))
                   for v in VARIANTS}
            same = all(res["reference"][k] == res["fast"][k] for k in ("dispositions", "tables"))
            emit({"mode": "equivalence", "system": system, "n": a.n, "seed": 2, "identical": same,
                  **{v: {k: res[v][k] for k in ("dispositions", "tables")} for v in VARIANTS}})
            print("equivalence", system, same, flush=True)
            if not same:
                return 1
        for mode, fn, reps in (("closed", pd.closed_run, a.reps), ("components", pd.components_run, a.comp_reps)):
            for rep in range(1, reps + 1):
                order = list(SYSTEMS)
                random.Random(rep).shuffle(order)
                for i, system in enumerate(order):
                    variants = list(VARIANTS)
                    random.Random(rep * 1000 + i).shuffle(variants)
                    for v in variants:
                        r = perf_ab.in_child(with_variant, v, fn, system, a.n, a.batch, rep, tmp)
                        r.update(rep=rep, variant_order=variants)
                        emit(r)
                        value = (f"{r['throughput_msg_s']:.0f} msg/s" if mode == "closed"
                                 else f"{r['us_per_msg_total']:.1f} us/msg")
                        print(f"{mode} rep {rep} {system:5s} {v:9s} {value}", flush=True)
    print("fastcanon done", mp.current_process().pid)
    return 0


if __name__ == "__main__":
    sys.exit(main())
