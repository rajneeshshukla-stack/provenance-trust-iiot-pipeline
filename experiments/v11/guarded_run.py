#!/usr/bin/env python3
"""Run one experiment step with an environment preflight, a provenance record and a memory watchdog (AMENDMENT_01).

usage: guarded_run.py --id E11-11d --name sust_pbti1000 --reviewers "R2-18-A" --record DIR [--need-mb 3000]
       [--min-avail-mb 1000] [--stop-file F] [--allow-ram-fs] [--result PATH ...] -- COMMAND ...

Writes DIR/<name>.provenance.json (status "running" before the start, completed afterwards) and DIR/<name>.monitor.csv
(one sample per second).  Every database file the command (or a child) holds open is recorded with the filesystem it
is on; an open database on RAM-backed storage makes the run invalid unless --allow-ram-fs was given.
Exit status: the command's; 95 preflight failed; 96 RAM-backed database observed; 97 stopped by watchdog or stop file.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import env_preflight  # noqa: E402


def proc_io(pid: int) -> dict | None:
    try:
        with open(f"/proc/{pid}/io", encoding="ascii") as fh:
            return {k: int(v) for k, v in (ln.split(":") for ln in fh)}
    except (OSError, ValueError):
        return None


def open_databases(pid: int) -> set:
    found = set()
    try:
        for fd in os.listdir(f"/proc/{pid}/fd"):
            try:
                target = os.readlink(f"/proc/{pid}/fd/{fd}")
            except OSError:
                continue
            target = target.removesuffix(" (deleted)")
            if ".db" in os.path.basename(target):
                found.add(target)
    except OSError:
        pass
    return found


def diskstats(dev: tuple) -> tuple:
    """(sectors read, sectors written) of the block device, (0, 0) if it is not a block device (tmpfs)."""
    try:
        with open("/proc/diskstats", encoding="ascii") as fh:
            for ln in fh:
                f = ln.split()
                if (int(f[0]), int(f[1])) == dev:
                    return int(f[5]), int(f[9])
    except OSError:
        pass
    return 0, 0


def vm_counters() -> dict:
    """Guest paging, reclaim/compaction stalls and pressure-stall time (cumulative; AMENDMENT_02 section 3)."""
    out: dict = {}
    try:
        with open("/proc/vmstat", encoding="ascii") as fh:
            for ln in fh:
                k, v = ln.split()
                if k in ("pswpin", "pswpout", "pgmajfault", "compact_stall") or k.startswith("allocstall"):
                    key = "allocstall" if k.startswith("allocstall") else k
                    out[key] = out.get(key, 0) + int(v)
    except (OSError, ValueError):
        pass
    for res in ("cpu", "memory", "io"):
        try:
            with open(f"/proc/pressure/{res}", encoding="ascii") as fh:
                for ln in fh:
                    kind, *kv = ln.split()
                    out[f"psi_{res}_{kind}_us"] = int(dict(x.split("=") for x in kv)["total"])
        except (OSError, KeyError, ValueError):
            pass
    return out


VM_KEYS = ("pswpin", "pswpout", "pgmajfault", "compact_stall", "allocstall", "psi_cpu_some_us",
           "psi_memory_some_us", "psi_memory_full_us", "psi_io_some_us", "psi_io_full_us")


def cgroup_dir() -> Path | None:
    with open("/proc/self/cgroup", encoding="ascii") as fh:
        for ln in fh:
            if ln.startswith("0::"):
                return Path("/sys/fs/cgroup") / ln[3:].strip().lstrip("/")
    return None


def read_text(p: Path) -> str | None:
    try:
        return p.read_text().strip()
    except OSError:
        return None


def file_record(path: str) -> dict:
    p = Path(path) if os.path.isabs(path) else Path.cwd() / path
    if not p.exists():
        return {"path": path, "exists": False}
    data = p.read_bytes()
    return {"path": path, "exists": True, "bytes": len(data), "lines": data.count(b"\n"),
            "sha256": hashlib.sha256(data).hexdigest()}


def main() -> int:
    argv = sys.argv[1:]
    if "--" not in argv:
        raise SystemExit("guarded_run: give the command after --")
    cut = argv.index("--")
    opts, cmd = argv[:cut], argv[cut + 1:]
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--reviewers", default="")
    ap.add_argument("--record", required=True)
    ap.add_argument("--need-mb", type=int, default=1500)
    ap.add_argument("--min-avail-mb", type=int, default=1000)
    ap.add_argument("--min-disk-gb", type=float, default=10)
    ap.add_argument("--stop-file", default=None)
    ap.add_argument("--allow-ram-fs", action="store_true")
    ap.add_argument("--seed", default=None)
    ap.add_argument("--result", action="append", default=[])
    a = ap.parse_args(opts)

    record = Path(a.record)
    record.mkdir(parents=True, exist_ok=True)
    prov_path = record / f"{a.name}.provenance.json"
    tmp = tempfile.gettempdir()

    problems = []
    for var in ("TMPDIR", "SQLITE_TMPDIR"):
        if not os.environ.get(var):
            problems.append(f"{var} is not set")
    mount = env_preflight.mount_of(tmp)
    if mount["fstype"] in env_preflight.RAM_BACKED or mount["fstype"] == "unknown":
        problems.append(f"temporary directory {tmp} is on {mount['fstype']}")
    free_gb = shutil.disk_usage(tmp).free / 1e9
    if free_gb < a.min_disk_gb:
        problems.append(f"only {free_gb:.1f} GB free on {tmp}")
    avail = env_preflight.meminfo()["MemAvailable"] // 1024
    if avail < a.need_mb:
        problems.append(f"MemAvailable {avail} MB, step needs {a.need_mb} MB")
    if a.stop_file and os.path.exists(a.stop_file):
        problems.append("stop file present")

    prov = {"experiment_id": a.id, "name": a.name, "reviewer_ids": [x for x in a.reviewers.split(";") if x],
            "command": cmd, "seed": a.seed, "cwd": os.getcwd(), "environment": env_preflight.env_record(tmp, ROOT),
            "watchdog": {"need_mb": a.need_mb, "min_avail_mb": a.min_avail_mb, "allow_ram_fs": a.allow_ram_fs},
            "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "status": "running"}
    if problems:
        prov.update(status="preflight failed", problems=problems, ended=prov["started"])
        prov_path.write_text(json.dumps(prov, indent=1))
        print("guarded_run: preflight failed: " + "; ".join(problems), flush=True)
        return 95
    prov_path.write_text(json.dumps(prov, indent=1))

    dev = (os.major(os.stat(tmp).st_dev), os.minor(os.stat(tmp).st_dev))
    disk0 = diskstats(dev)
    child = subprocess.Popen(cmd, start_new_session=True)
    ps = psutil.Process(child.pid)
    psutil.cpu_percent(None)
    io_seen, cpu_seen, databases = {}, {}, {}
    peak_rss, min_avail, max_swap, stopped, t0 = 0.0, avail, 0, None, time.monotonic()
    mon = open(record / f"{a.name}.monitor.csv", "w", newline="")
    w = csv.writer(mon)
    w.writerow(["t_s", "procs", "rss_tree_mb", "mem_available_mb", "swap_used_mb", "cpu_pct_system", "cpu_tree_s",
                "write_bytes_tree_mb", "disk_sectors_read", "disk_sectors_written", *VM_KEYS])
    vm0 = vm_counters()
    while child.poll() is None:
        rss = 0
        try:
            procs = [ps] + ps.children(recursive=True)
        except psutil.Error:
            procs = []
        for p in procs:
            try:
                rss += p.memory_info().rss
                t = p.cpu_times()
                cpu_seen[p.pid] = t.user + t.system
            except psutil.Error:
                continue
            io = proc_io(p.pid)
            if io:
                io_seen[p.pid] = io
            for d in open_databases(p.pid):
                if d not in databases:
                    databases[d] = env_preflight.mount_of(os.path.dirname(d))["fstype"]
        mi = env_preflight.meminfo()
        avail = mi["MemAvailable"] // 1024
        swap = (mi["SwapTotal"] - mi["SwapFree"]) // 1024
        sectors = diskstats(dev)
        peak_rss, min_avail, max_swap = max(peak_rss, rss / 2 ** 20), min(min_avail, avail), max(max_swap, swap)
        vm = vm_counters()
        w.writerow([round(time.monotonic() - t0, 1), len(procs), round(rss / 2 ** 20), avail, swap,
                    psutil.cpu_percent(None), round(sum(cpu_seen.values()), 1),
                    round(sum(x.get("write_bytes", 0) for x in io_seen.values()) / 1e6, 1),
                    sectors[0] - disk0[0], sectors[1] - disk0[1],
                    *[vm.get(k, 0) - vm0.get(k, 0) for k in VM_KEYS]])
        mon.flush()
        if avail < a.min_avail_mb:
            stopped = f"MemAvailable {avail} MB below {a.min_avail_mb} MB"
        elif a.stop_file and os.path.exists(a.stop_file):
            stopped = "stop file: " + Path(a.stop_file).read_text(errors="replace").strip()[:200]
        if stopped:
            os.killpg(child.pid, signal.SIGTERM)
            try:
                child.wait(15)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
            break
        time.sleep(1.0)
    rc = child.wait()
    mon.close()
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    sectors = diskstats(dev)
    ram_dbs = {d: f for d, f in databases.items() if f in env_preflight.RAM_BACKED or f == "unknown"}
    if stopped:
        status, code = "stopped by watchdog", 97
    elif ram_dbs and not a.allow_ram_fs:
        status, code = "invalid: RAM-backed database observed", 96
    elif rc != 0:
        status, code = "failed", rc if rc > 0 else 1
    else:
        status, code = "success", 0
    cg = cgroup_dir()
    vm = vm_counters()
    paging = {k: vm.get(k, 0) - vm0.get(k, 0) for k in VM_KEYS}
    duration = time.monotonic() - t0
    paging["swapped_pages"] = paging["pswpin"] + paging["pswpout"]
    paging["flagged"] = paging["swapped_pages"] > 0 or paging["psi_memory_full_us"] > 0.005 * duration * 1e6
    prov.update(status=status, exit_code=rc, ended=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                duration_s=round(duration, 1), stopped_reason=stopped, guest_paging=paging,
                peak_rss_tree_mb_sampled=round(peak_rss), max_rss_single_process_mb=round(usage.ru_maxrss / 1024),
                cpu_user_s=round(usage.ru_utime, 1), cpu_system_s=round(usage.ru_stime, 1),
                min_mem_available_mb=min_avail, max_swap_used_mb=max_swap,
                write_bytes_tree_mb_sampled=round(sum(x.get("write_bytes", 0) for x in io_seen.values()) / 1e6, 1),
                disk_read_mb=round((sectors[0] - disk0[0]) * 512 / 1e6, 1),
                disk_written_mb=round((sectors[1] - disk0[1]) * 512 / 1e6, 1),
                cgroup={"memory_max": read_text(cg / "memory.max"), "memory_peak": read_text(cg / "memory.peak"),
                        "memory_events": read_text(cg / "memory.events")} if cg else None,
                databases_observed=databases, ram_backed_databases=sorted(ram_dbs),
                monitor_csv=f"{a.name}.monitor.csv", results=[file_record(x) for x in a.result])
    prov_path.write_text(json.dumps(prov, indent=1))
    print(f"guarded_run: {a.name}: {status} (exit {rc}, {prov['duration_s']} s, peak RSS {peak_rss:.0f} MB, "
          f"min available {min_avail} MB, databases on {sorted(set(databases.values()))}, "
          f"swapped pages {paging['swapped_pages']}, paging flag {paging['flagged']})", flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
