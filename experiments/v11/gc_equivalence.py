#!/usr/bin/env python3
"""E11-11o prerequisite (AMENDMENT_02 section 5): is behaviour and stored data identical with the cyclic collector off?

One encoded stream (seed 2), three forked runs per system: collector on, on again (determinism control) and off.
Compares dispositions and digests of the stored inputs, evidence and other append-only rows, registry and current
values.  Checkpoint signatures, and the chain field that hashes them, are removed before comparing.  Exit status 0 only
if all three agree for every system.

usage: python3 experiments/v11/gc_equivalence.py --out results/v11/gc_equivalence.json [--n 20000]
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import json
import multiprocessing as mp
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import env_preflight                 # noqa: E402
import perf_durable as pd            # noqa: E402


def digest_db(path: str) -> dict:
    db = sqlite3.connect(path)
    out = {}
    for table, query in (("blobs", "SELECT ns, d, data FROM blobs ORDER BY ns, d"),
                         ("alog", "SELECT tbl, seq, data FROM alog ORDER BY tbl, seq"),
                         ("kv", "SELECT tbl, k, data FROM kv ORDER BY tbl, k")):
        h, n = hashlib.sha256(), 0
        for row in db.execute(query):
            if table == "alog" and row[0] == "checkpoint":
                ck = json.loads(row[2])
                row = (row[0], row[1], json.dumps({k: v for k, v in ck.items() if k not in ("sig", "prev")},
                                                  sort_keys=True).encode())
            h.update(repr((row[0], row[1], bytes(row[2]) if not isinstance(row[2], str) else row[2])).encode())
            n += 1
        out[table] = {"rows": n, "sha256": h.hexdigest()}
    db.close()
    return out


def run(system, mode, stream, path, conn):
    topo, trust, policy, vkeys, msgs = stream
    sysobj, store = pd.make(system, trust, policy, vkeys, path)
    if mode == "off":
        gc.disable()
    for i, (t, g, wire) in enumerate(msgs):
        sysobj.ingest(wire, t, pd.meta_for(topo, g, i))
        if (i + 1) % 200 == 0:
            store.flush()
    sysobj.finalize(msgs[-1][0] + 1_000)
    store.flush()
    counts = dict(sysobj.counts)
    store.close()
    unreachable = None
    if mode == "off":
        gc.enable()
        unreachable = gc.collect()
    conn.send({"dispositions": counts, "tables": digest_db(path), "unreachable_after_run": unreachable})
    conn.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--n", type=int, default=20_000)
    a = ap.parse_args()
    tmp = tempfile.mkdtemp(prefix="pbti-gceq-")
    env_preflight.require_disk_backed(tmp)
    res = {"env": env_preflight.env_record(tmp, ROOT), "n": a.n, "seed": 2, "systems": {}}
    ctx = mp.get_context("fork")
    ok = True
    for system in ("PBTI", "B2"):
        stream = pd.encode_stream(system, a.n, 2)
        arms = {}
        for label, mode in (("on", "on"), ("on again", "on"), ("off", "off")):
            path = os.path.join(tmp, f"eq-{system}-{label.replace(' ', '_')}.db")
            recv, send = ctx.Pipe(duplex=False)
            p = ctx.Process(target=run, args=(system, mode, stream, path, send))
            p.start()
            send.close()
            arms[label] = recv.recv()
            p.join()
            for f in (path, path + "-wal", path + "-shm"):
                if os.path.exists(f):
                    os.remove(f)
        key = lambda r: (r["dispositions"], r["tables"])  # noqa: E731
        deterministic = key(arms["on"]) == key(arms["on again"])
        equal = key(arms["on"]) == key(arms["off"])
        ok = ok and deterministic and equal
        res["systems"][system] = {"arms": arms, "deterministic": deterministic, "off_equals_on": equal}
        print(system, "deterministic", deterministic, "off equals on", equal,
              "unreachable", arms["off"]["unreachable_after_run"], flush=True)
    res["pass"] = ok
    Path(a.out).write_text(json.dumps(res, indent=1), encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
