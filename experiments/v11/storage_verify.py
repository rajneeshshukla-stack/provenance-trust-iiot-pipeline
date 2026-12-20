#!/usr/bin/env python3
"""E11-11l (AMENDMENT_01): independent accounting of the durable bytes per message, on a disk-backed database.

For each system the closed-loop stream of perf_durable (n messages, commit every 200, seed 1) is processed and the
storage is then measured in several ways: sizes of the database, write-ahead-log and shared-memory files before the
checkpoint; the checkpoint result; main-file size after PRAGMA wal_checkpoint(TRUNCATE) (the harness's metric) and
after close; page count x page size; free pages; page bytes per table and index from the dbstat virtual table;
allocated blocks; logical payload bytes; rows per table and namespace.  Consistency between the methods is checked.

usage: python3 experiments/v11/storage_verify.py --out results/v11/perf_disk/storage_verify.jsonl [--n 20000]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import env_preflight                 # noqa: E402
import perf_durable as pd            # noqa: E402

SUFFIX = (("db", ""), ("wal", "-wal"), ("shm", "-shm"))


def sizes(path: str) -> dict:
    return {k: (os.path.getsize(path + s) if os.path.exists(path + s) else 0) for k, s in SUFFIX}


def allocated(path: str) -> dict:
    return {k: (os.stat(path + s).st_blocks * 512 if os.path.exists(path + s) else 0) for k, s in SUFFIX}


def measure(name: str, n: int, batch: int, tmp: str) -> dict:
    topo, trust, policy, vkeys, msgs = pd.encode_stream(name, n, 1)
    path = os.path.join(tmp, f"{name}.db")
    sysobj, store = pd.make(name, trust, policy, vkeys, path)
    for i, (t, g, wire) in enumerate(msgs):
        sysobj.ingest(wire, t, pd.meta_for(topo, g, i))
        if (i + 1) % batch == 0:
            store.flush()
    sysobj.finalize(msgs[-1][0] + 1_000)
    store.flush()
    pre, pre_alloc = sizes(path), allocated(path)
    db = store.db
    settings = env_preflight.sqlite_settings(db)
    checkpoint = list(db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone())      # (busy, log pages, moved)
    post, post_alloc = sizes(path), allocated(path)
    pragma = {k: db.execute(f"PRAGMA {k}").fetchone()[0] for k in ("page_size", "page_count", "freelist_count")}
    objects = {r[0]: {"page_bytes": r[1], "payload_bytes": r[2], "unused_bytes": r[3], "pages": r[4]} for r in
               db.execute("SELECT name, SUM(pgsize), SUM(payload), SUM(unused), COUNT(*) FROM dbstat GROUP BY name")}
    rows = {}
    for table, column in (("blobs", "ns"), ("alog", "tbl"), ("kv", "tbl")):
        for key, count in db.execute(f"SELECT {column}, COUNT(*) FROM {table} GROUP BY {column}"):
            rows[f"{table}:{key}"] = count
    logical = pd.table_bytes(store)
    db.close()
    closed, closed_alloc = sizes(path), allocated(path)
    used = pragma["page_size"] * (pragma["page_count"] - pragma["freelist_count"])
    checks = {"checkpoint_complete": checkpoint[0] == 0 and post["wal"] == 0,
              "page_count_matches_file": pragma["page_size"] * pragma["page_count"] == post["db"],
              "dbstat_matches_used_pages": sum(o["page_bytes"] for o in objects.values()) == used,
              "closed_size_matches_checkpointed": closed["db"] == post["db"] and closed["wal"] == 0}
    per = lambda x: x / n  # noqa: E731
    return {"system": name, "n": n, "batch": batch, "db_fs": env_preflight.mount_of(tmp)["fstype"],
            "sqlite": settings, "dispositions": dict(sysobj.counts), "checkpoint": checkpoint, "checks": checks,
            "bytes_per_msg": {
                "harness_main_file_after_checkpoint": per(post["db"]),
                "main_file_after_close": per(closed["db"]),
                "db_plus_wal_plus_shm_before_checkpoint": per(sum(pre.values())),
                "allocated_blocks_after_close": per(sum(closed_alloc.values())),
                "used_pages_dbstat": per(used),
                "logical_payload": per(sum(logical.values()))},
            "files_before_checkpoint": pre, "allocated_before_checkpoint": pre_alloc, "files_after_checkpoint": post,
            "allocated_after_checkpoint": post_alloc, "pragma": pragma,
            "objects_bytes_per_msg": {k: per(v["page_bytes"]) for k, v in objects.items()},
            "logical_bytes_per_msg": {k: per(v) for k, v in logical.items()}, "rows_per_msg": {k: per(v) for k, v in
                                                                                              rows.items()}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--n", type=int, default=20_000)
    ap.add_argument("--batch", type=int, default=200)
    a = ap.parse_args()
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="pbti-storage-verify-")
    env_preflight.require_disk_backed(tmp)
    rows = []
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"host": pd.host(), "args": vars(a), "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                             "env": env_preflight.env_record(tmp, ROOT)}) + "\n")
        for name in pd.SYSTEMS:
            r = measure(name, a.n, a.batch, tmp)
            rows.append(r)
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            print(name, {k: round(v) for k, v in r["bytes_per_msg"].items()}, "checks", r["checks"], flush=True)
    by = {r["system"]: r["bytes_per_msg"] for r in rows}
    for definition in by["B2"]:
        print(f"{definition:42s} PBTI/B2 {by['PBTI'][definition] / by['B2'][definition]:.3f}  "
              f"blobs/B2 {by['PBTI-blobs'][definition] / by['B2'][definition]:.3f}  "
              f"PBTI/B3 {by['PBTI'][definition] / by['B3'][definition]:.3f}")
    bad = [(r["system"], k) for r in rows for k, ok in r["checks"].items() if not ok]
    if bad:
        raise SystemExit(f"storage accounting checks failed: {bad}")


if __name__ == "__main__":
    main()
