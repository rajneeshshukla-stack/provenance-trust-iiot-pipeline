#!/usr/bin/env python3
"""One closed-loop run of one system, used by fsync_count.sh to count sync system calls (timing not reported).
usage: python3 experiments/v11/fsync_target.py SYSTEM N"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import env_preflight        # noqa: E402
import perf_durable as pd   # noqa: E402

tmp = tempfile.mkdtemp(prefix="pbti-fsync-")
env_preflight.require_disk_backed(tmp)
r = pd.closed_run(sys.argv[1], int(sys.argv[2]), 200, 1, tmp)
print(json.dumps({"n": r["n"], "batch": r["batch"], "db_fs": r["db_fs"], "sqlite": r["sqlite"],
                  "db_bytes_per_msg": r["db_bytes_per_msg"]}))
