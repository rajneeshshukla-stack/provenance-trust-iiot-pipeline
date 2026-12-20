#!/usr/bin/env python3
"""E11-11j (AMENDMENT_01): payload-size variation, prespecified in PROTOCOL_V11 section 5 as part of the wall-clock
study.  The closed-loop measurement of perf_durable with k numeric payload fields (k = 4 is the standard payload), on
disk-backed databases; each run is a fresh forked process, order random within each repetition.  Messages above the
4096-byte envelope limit would be rejected, so the largest k stays below it; every run checks that all messages were
accepted.

usage: python3 experiments/v11/perf_payload.py --out-dir results/v11/perf_disk [--reps 5] [--comp-reps 3]
writes payload_closed.jsonl and payload_components.jsonl
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import env_preflight                 # noqa: E402
import perf_durable as pd            # noqa: E402
from perf_ab import in_child         # noqa: E402

FIELDS = (4, 16, 64, 192)
SYSTEMS = ("B2", "PBTI-blobs", "PBTI")
BASE_PAYLOAD = pd.payload


def with_fields(k: int):
    def payload(rng, t):
        p = BASE_PAYLOAD(rng, t)
        for i in range(k - len(p)):
            p[f"x{i:03d}"] = round(10 + rng.gauss(0, 0.5), 3)
        return p
    return payload


def closed_k(name, k, n, batch, seed, tmp):
    pd.payload = with_fields(k)
    r = pd.closed_run(name, n, batch, seed, tmp)
    bad = {d: c for d, c in r["dispositions"].items() if not d.startswith("ACCEPT")}
    if bad or sum(r["dispositions"].values()) != n:
        raise RuntimeError(f"{name} k={k}: not every message accepted: {r['dispositions']}")
    return dict(r, fields=k)


def components_k(name, k, n, batch, seed, tmp):
    pd.payload = with_fields(k)
    return dict(pd.components_run(name, n, batch, seed, tmp), fields=k)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--comp-reps", type=int, default=3)
    ap.add_argument("--n", type=int, default=20_000)
    ap.add_argument("--batch", type=int, default=200)
    a = ap.parse_args()
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="pbti-payload-")
    env_preflight.require_disk_backed(tmp)
    plan = [("payload_closed.jsonl", closed_k, SYSTEMS, a.reps), ("payload_components.jsonl", components_k,
                                                                 ("B2", "PBTI"), a.comp_reps)]
    for fname, fn, systems, reps in plan:
        path = out / fname
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"host": pd.host(), "args": vars(a), "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                                 "env": env_preflight.env_record(tmp, ROOT)}) + "\n")
            for rep in range(1, reps + 1):
                cells = [(s, k) for s in systems for k in FIELDS]
                random.Random(rep).shuffle(cells)
                for s, k in cells:
                    r = in_child(fn, s, k, a.n, a.batch, rep, tmp)
                    r["rep"] = rep
                    fh.write(json.dumps(r) + "\n")
                    fh.flush()
                    head = (f"{r['throughput_msg_s']:.0f} msg/s, wire {r['wire_bytes']:.0f} B, "
                            f"{r['db_bytes_per_msg']:.0f} B/msg") if "throughput_msg_s" in r else \
                        f"{r['us_per_msg_total']:.1f} us/msg"
                    print(f"rep {rep} {s:10s} k={k:3d} {head}", flush=True)


if __name__ == "__main__":
    main()
