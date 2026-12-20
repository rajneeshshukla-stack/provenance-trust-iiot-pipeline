#!/usr/bin/env python3
"""Environment preflight and provenance for timing and storage experiments (audit finding AUD-09, AMENDMENT_01).

require_disk_backed(path)   refuse tmpfs/ramfs (or an unknown filesystem) unless PBTI_ALLOW_RAM_FS=1 states that a
                            RAM-backed arm is intended
mount_of(path)              the mount that holds `path`, from /proc/self/mountinfo
sqlite_settings(db)         journal mode, synchronous level, page size and WAL checkpoint threshold as observed
env_record(db_dir, root)    host, kernel, WSL, CPU, memory, swap, filesystem, SQLite and git facts for a manifest

Linux only.  "Disk-backed" means a filesystem on a block device; it does not mean that every write reached persistent
media (SQLite synchronous level, page cache and virtual-disk caching decide that).
"""
from __future__ import annotations

import hashlib
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

RAM_BACKED = {"tmpfs", "ramfs", "devtmpfs"}
ALLOW = "PBTI_ALLOW_RAM_FS"


def mount_of(path) -> dict:
    real = os.path.realpath(path)
    best = {"path": str(path), "real_path": real, "mount_point": None, "fstype": "unknown", "source": None,
            "options": None}
    with open("/proc/self/mountinfo", encoding="utf-8") as fh:
        for line in fh:
            left, _, right = line.rstrip("\n").partition(" - ")
            f = left.split()
            point = f[4].encode("utf-8").decode("unicode_escape")
            if real != point and not real.startswith(point.rstrip("/") + "/"):
                continue
            if best["mount_point"] is not None and len(point) < len(best["mount_point"]):
                continue                                    # a later line with an equal mount point shadows earlier ones
            r = right.split()
            best.update(mount_point=point, fstype=r[0], source=r[1], options=f[5] + ";" + (r[2] if len(r) > 2 else ""))
    return best


def require_disk_backed(path, purpose: str = "database") -> dict:
    m = mount_of(path)
    if (m["fstype"] in RAM_BACKED or m["fstype"] == "unknown") and os.environ.get(ALLOW) != "1":
        raise SystemExit(f"preflight: {purpose} directory {path} is on '{m['fstype']}' (RAM-backed or unknown). Set "
                         f"TMPDIR and SQLITE_TMPDIR to a directory on a disk filesystem, or {ALLOW}=1 for a deliberate "
                         "RAM-backed arm.")
    return m


def sqlite_settings(db) -> dict:
    def pragma(name):
        return db.execute(f"PRAGMA {name}").fetchone()[0]
    return {"journal_mode": pragma("journal_mode"), "synchronous": pragma("synchronous"),
            "page_size": pragma("page_size"), "wal_autocheckpoint": pragma("wal_autocheckpoint")}


def meminfo() -> dict:
    """/proc/meminfo in kB."""
    with open("/proc/meminfo", encoding="ascii") as fh:
        return {k: int(v.split()[0]) for k, v in (ln.split(":", 1) for ln in fh)}


def _field(path: str, prefix: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as fh:
            for ln in fh:
                if ln.startswith(prefix):
                    sep = ":" if ":" in ln else "="
                    return ln.split(sep, 1)[1].strip().strip('"')
    except OSError:
        return None
    return None


def git_state(root) -> dict:
    def git(*args):
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True).stdout
    scope = ("src", "experiments", "analysis", "research")
    dirty = git("status", "--porcelain", "--", *scope)
    diff = git("diff", "HEAD", "--", *scope)
    return {"commit": git("rev-parse", "HEAD").strip(), "dirty": bool(dirty.strip()),
            "dirty_files": [ln[3:] for ln in dirty.splitlines()],
            "diff_sha256": hashlib.sha256(diff.encode()).hexdigest() if diff else None}


def env_record(db_dir=None, root=None) -> dict:
    mi = meminfo()
    rec = {"recorded": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "platform": platform.platform(),
           "kernel": platform.release(), "os": _field("/etc/os-release", "PRETTY_NAME"),
           "wsl_version": os.environ.get("PBTI_WSL_VERSION"), "windows_version": os.environ.get("PBTI_WINDOWS_VERSION"),
           "cpu": _field("/proc/cpuinfo", "model name"), "logical_cpus": os.cpu_count(),
           "mem_total_mb": mi["MemTotal"] // 1024, "mem_available_mb": mi["MemAvailable"] // 1024,
           "swap_total_mb": mi["SwapTotal"] // 1024, "swap_free_mb": mi["SwapFree"] // 1024,
           "python": sys.version.split()[0], "sqlite": sqlite3.sqlite_version,
           "tmpdir_env": os.environ.get("TMPDIR"), "sqlite_tmpdir_env": os.environ.get("SQLITE_TMPDIR"),
           "tempdir_used": tempfile.gettempdir()}
    if db_dir is not None:
        rec["db_mount"] = mount_of(db_dir)
        rec["disk_free_gb"] = round(shutil.disk_usage(db_dir).free / 1e9, 1)
    if root is not None:
        rec["git"] = git_state(root)
    return rec
