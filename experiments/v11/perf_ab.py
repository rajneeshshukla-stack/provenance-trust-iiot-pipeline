#!/usr/bin/env python3
"""E11-11k (AMENDMENT_01): the same closed-loop and component measurements with databases on a disk filesystem and on
a RAM-backed filesystem, paired and interleaved.  For every repetition the systems run in random order and, for each
system, the two media run back to back in random order; each run is a fresh forked process.  The disk rows are the
reported equal-durability measurements (E11-11a closed loop, E11-11b components).

usage: python3 experiments/v11/perf_ab.py --out-dir results/v11/perf_disk --ram-dir /tmp [--reps 7] [--comp-reps 3]
writes closed.jsonl and components.jsonl (disk) and ab_ram_closed.jsonl and ab_ram_components.jsonl (RAM)
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import random
import resource
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import env_preflight                 # noqa: E402
import perf_durable as pd            # noqa: E402

COMPONENT_SYSTEMS = ("B2", "B3", "PBTI", "PBTI-blobs")


def proc_io() -> dict:
    with open("/proc/self/io", encoding="ascii") as fh:
        return {k: int(v) for k, v in (ln.split(":") for ln in fh)}


def _child(fn, args, conn):
    io0, r0 = proc_io(), resource.getrusage(resource.RUSAGE_SELF)
    try:
        res = fn(*args)
        io1, r1 = proc_io(), resource.getrusage(resource.RUSAGE_SELF)
        res.update(peak_rss_mb=round(r1.ru_maxrss / 1024, 1), user_cpu_s=round(r1.ru_utime - r0.ru_utime, 3),
                   system_cpu_s=round(r1.ru_stime - r0.ru_stime, 3),
                   write_bytes_mb=round((io1["write_bytes"] - io0["write_bytes"]) / 1e6, 2),
                   write_syscalls=io1["syscw"] - io0["syscw"], major_faults=r1.ru_majflt - r0.ru_majflt)
        conn.send(res)
    except BaseException as e:  # noqa: BLE001
        conn.send({"error": repr(e)})
    conn.close()


def in_child(fn, *args) -> dict:
    ctx = mp.get_context("fork")
    recv, send = ctx.Pipe(duplex=False)
    p = ctx.Process(target=_child, args=(fn, args, send))
    p.start()
    send.close()
    res = recv.recv()
    p.join()
    if "error" in res:
        raise SystemExit(f"{fn.__name__}{args[:4]}: {res['error']}")
    return res


def header(path: Path, a, medium: str, d: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"host": pd.host(), "args": vars(a), "medium": medium,
                             "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                             "env": env_preflight.env_record(d, ROOT)}) + "\n")


def append(path: Path, row: dict) -> None:
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--ram-dir", default="/tmp")
    ap.add_argument("--reps", type=int, default=7)
    ap.add_argument("--comp-reps", type=int, default=3)
    ap.add_argument("--n", type=int, default=20_000)
    ap.add_argument("--batch", type=int, default=200)
    a = ap.parse_args()
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    disk = tempfile.mkdtemp(prefix="pbti-ab-disk-")
    env_preflight.require_disk_backed(disk)
    ram = tempfile.mkdtemp(prefix="pbti-ab-ram-", dir=a.ram_dir)
    if env_preflight.mount_of(ram)["fstype"] not in env_preflight.RAM_BACKED:
        raise SystemExit(f"--ram-dir {a.ram_dir} is not RAM-backed; the comparison would be meaningless")
    dirs = {"disk": disk, "ram": ram}
    files = {("closed", "disk"): out / "closed.jsonl", ("closed", "ram"): out / "ab_ram_closed.jsonl",
             ("components", "disk"): out / "components.jsonl", ("components", "ram"): out / "ab_ram_components.jsonl"}
    for (mode, medium), path in files.items():
        header(path, a, medium, dirs[medium])
    plan = [("closed", pd.closed_run, pd.SYSTEMS, a.reps), ("components", pd.components_run, COMPONENT_SYSTEMS,
                                                            a.comp_reps)]
    for mode, fn, systems, reps in plan:
        for rep in range(1, reps + 1):
            order = list(systems)
            random.Random(rep).shuffle(order)
            for i, s in enumerate(order):
                media = ["disk", "ram"]
                random.Random(rep * 1000 + i).shuffle(media)
                for m in media:
                    r = in_child(fn, s, a.n, a.batch, rep, dirs[m])
                    r.update(rep=rep, medium=m, media_order=media)
                    append(files[(mode, m)], r)
                    head = (f"{r['throughput_msg_s']:.0f} msg/s, {r['db_bytes_per_msg']:.0f} B/msg" if mode == "closed"
                            else f"{r['us_per_msg_total']:.1f} us/msg")
                    print(f"{mode} rep {rep} {s:10s} {m:4s} {head}", flush=True)
    for d in dirs.values():
        shutil.rmtree(d, ignore_errors=True)
    print("A/B done", os.getpid())


if __name__ == "__main__":
    main()
