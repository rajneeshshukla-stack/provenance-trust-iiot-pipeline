#!/usr/bin/env python3
"""E11-11r (AMENDMENT_03; secondary): perf_durable's sustained run with the reference canonicalizer, or the
byte-identical fast one, in the verifier process only.  The load generator always uses the reference.  The measured code
is perf_durable's; the output has the same format, plus the variant.

usage: python3 experiments/v11/sustained_canonvariant.py --system PBTI --canon fast --rate 1000 --seconds 300 --seed 2 --out F
"""
from __future__ import annotations

import argparse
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
from pbti.v11 import fastcanon       # noqa: E402

ORIGINAL_PRODUCER = pd.producer


def producer_reference(*args):
    fastcanon.uninstall()
    return ORIGINAL_PRODUCER(*args)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--system", required=True, choices=["PBTI", "B2"])
    ap.add_argument("--canon", required=True, choices=["reference", "fast"])
    ap.add_argument("--rate", type=float, default=1000)
    ap.add_argument("--seconds", type=float, default=300)
    ap.add_argument("--seed", type=int, default=2)
    ap.add_argument("--batch", type=int, default=200)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="pbti-canon-")
    env_preflight.require_disk_backed(tmp)
    pd.producer = producer_reference
    with open(out, "a") as fh:
        fh.write(json.dumps({"host": pd.host(), "args": vars(a), "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                             "env": env_preflight.env_record(tmp, ROOT)}) + "\n")
        fh.flush()
        with open(out.with_name(out.stem + ".series"), "w") as sink:
            if a.canon == "fast":
                fastcanon.install()
            r = pd.sustained_run(a.system, a.rate, a.seconds, a.batch, a.seed, tmp, series_sink=sink)
        r.update(canonicalizer=a.canon)
        fh.write(json.dumps(r) + "\n")
    print({k: v for k, v in r.items() if k != "series"}, flush=True)


if __name__ == "__main__":
    main()
