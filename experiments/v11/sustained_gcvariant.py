#!/usr/bin/env python3
"""E11-11o (AMENDMENT_02 section 5; secondary configuration): perf_durable's sustained run with the cyclic garbage
collector off, or left on, in the verifier process only.  The load generator keeps it on.  The measured code is
perf_durable's; the output has the same format, plus the mode and the unreachable objects found afterwards.

usage: python3 experiments/v11/sustained_gcvariant.py --system PBTI --gc off --rate 1000 --seconds 360 --seed 2 --out F
"""
from __future__ import annotations

import argparse
import gc
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import env_preflight                 # noqa: E402
import perf_durable as pd            # noqa: E402

ORIGINAL_PRODUCER = pd.producer


def producer_with_gc(*args):
    gc.enable()
    return ORIGINAL_PRODUCER(*args)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--system", required=True, choices=["PBTI", "B2"])
    ap.add_argument("--gc", required=True, choices=["default", "off"])
    ap.add_argument("--rate", type=float, default=1000)
    ap.add_argument("--seconds", type=float, default=360)
    ap.add_argument("--seed", type=int, default=2)
    ap.add_argument("--batch", type=int, default=200)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="pbti-gcvar-")
    env_preflight.require_disk_backed(tmp)
    pd.producer = producer_with_gc
    with open(out, "a") as fh:
        fh.write(json.dumps({"host": pd.host(), "args": vars(a), "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                             "env": env_preflight.env_record(tmp, ROOT)}) + "\n")
        fh.flush()
        with open(out.with_name(out.stem + ".series"), "w") as sink:
            if a.gc == "off":
                gc.disable()
            r = pd.sustained_run(a.system, a.rate, a.seconds, a.batch, a.seed, tmp, series_sink=sink)
        unreachable = None
        if a.gc == "off":
            gc.enable()
            unreachable = gc.collect()
        r.update(gc=a.gc, unreachable_after_run=unreachable)
        fh.write(json.dumps(r) + "\n")
    print({k: v for k, v in r.items() if k != "series"}, flush=True)


if __name__ == "__main__":
    main()
