#!/usr/bin/env python3
"""E11-11: performance with equal durability (audit finding AUD-01; Reviewer 2 points 18, 19, minor 7; Reviewer 1
point 2).

Systems: B1-B4 (each persists its landing/ledger and current-value records, as before), PBTI with durable evidence
(PBTI) and the historical configuration that persisted blobs only (PBTI-blobs).  SQLite WAL, synchronous=NORMAL.

  closed      closed-loop saturation, group commit every --batch messages, randomized order over repetitions
  components  exclusive wall-clock time per component (PBTI, B2, B3)
  sustained   open loop: a producer process encodes and sends at a fixed rate; per-second queue depth, latency
              percentiles, CPU, RSS and database size; commit every --batch messages or 10 ms
  storage     durable bytes per received message with a fraction of invalid traffic, with and without digest-only
              retention of rejected inputs, and the auditor's verdict on each

The databases are created under the temporary directory (TMPDIR), which must be disk-backed (env_preflight;
AMENDMENT_01).

usage: python3 experiments/v11/perf_durable.py closed --out results/v11/perf_disk/closed.jsonl --reps 7
       python3 experiments/v11/perf_durable.py sustained --system PBTI --rate 1000 --seconds 900 --out ...
"""
from __future__ import annotations

import argparse
import json
import math
import multiprocessing as mp
import os
import platform
import queue as queue_mod
import random
import sys
import tempfile
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import env_preflight                                                             # noqa: E402  (AMENDMENT_01)

from pbti.audit import audit_pbti                                              # noqa: E402
from pbti.realtime import EdgeEncoder, Topology, build_identity, make_system   # noqa: E402
from pbti.store import SQLiteStore                                             # noqa: E402
from pbti.v11.durable import DurableStore, attach_durability                   # noqa: E402
from pbti.verifier import PBTIVerifier, VerifierConfig                         # noqa: E402

TOPO = dict(n_gw=4, dev_per_gw=6)
SYSTEMS = ("B1", "B2", "B3", "B4", "PBTI", "PBTI-blobs")


def wire_system(name: str) -> str:
    return "PBTI" if name.startswith("PBTI") else name


def payload(rng, t):
    s = t / 1000
    return {"temp_c": round(60 + 3 * math.sin(s / 20) + rng.gauss(0, 0.2), 2),
            "vib_mm_s": round(2 + rng.gauss(0, 0.05), 3), "press_bar": round(5 + rng.gauss(0, 0.02), 3),
            "flow_m3h": round(12 + rng.gauss(0, 0.1), 2)}


def make(name, trust, policy, vkeys, path):
    if name == "PBTI":
        store = DurableStore(path)
        v = PBTIVerifier(trust, policy, vkeys, store=store, cfg=VerifierConfig())
        attach_durability(v, store)
        return v, store
    store = SQLiteStore(path)
    if name == "PBTI-blobs":
        return PBTIVerifier(trust, policy, vkeys, store=store, cfg=VerifierConfig()), store
    return make_system(name, trust, policy, vkeys, store=store), store


def meta_for(topo, g, i):
    return {"tid": topo.wid(g), "tkid": f"wk:gw{g}:1", "new_session": i < topo.n_gw}


def encode_stream(name, n, seed):
    topo = Topology(seed, **TOPO)
    trust, policy, keys, vkeys = build_identity(topo)
    enc = EdgeEncoder(wire_system(name), topo, keys)
    rng = random.Random(seed)
    devs = [(g, j) for g in range(1, topo.n_gw + 1) for j in range(1, topo.dev_per_gw + 1)]
    msgs = []
    for i in range(n):
        g, j = devs[i % len(devs)]
        t = 10_000 + (i // len(devs)) * 12
        msgs.append((t, g, enc.encode(g, j, t, payload(rng, t))))
    return topo, trust, policy, vkeys, msgs


def db_size(path):
    return sum(os.path.getsize(p) for p in (path, path + "-wal") if os.path.exists(p))


def durable_bytes(store, path):
    store.flush()
    store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return os.path.getsize(path)


def table_bytes(store):
    """Payload bytes per logical table (excluding SQLite page and index overhead)."""
    store.flush()
    q = ("SELECT 'blobs:' || ns, SUM(LENGTH(data) + LENGTH(d)) FROM blobs GROUP BY ns UNION ALL "
         "SELECT 'log:' || tbl, SUM(LENGTH(data)) FROM alog GROUP BY tbl UNION ALL "
         "SELECT 'kv:' || tbl, SUM(LENGTH(data) + LENGTH(k)) FROM kv GROUP BY tbl")
    return {k: v for k, v in store.db.execute(q)}


def closed_run(name, n, batch, seed, tmp):
    topo, trust, policy, vkeys, msgs = encode_stream(name, n, seed)
    path = os.path.join(tmp, f"{name}-{seed}.db")
    sysobj, store = make(name, trust, policy, vkeys, path)
    env = {"db_fs": env_preflight.mount_of(tmp)["fstype"], "sqlite": env_preflight.sqlite_settings(store.db)}
    proc = psutil.Process()
    rss0 = proc.memory_info().rss
    svc = []
    cpu0, w0 = time.process_time(), time.perf_counter()
    for i, (t, g, wire) in enumerate(msgs):
        a = time.perf_counter_ns()
        sysobj.ingest(wire, t, meta_for(topo, g, i))
        if (i + 1) % batch == 0:
            store.flush()
        svc.append(time.perf_counter_ns() - a)
    sysobj.finalize(msgs[-1][0] + 1_000)
    store.flush()
    wall, cpu = time.perf_counter() - w0, time.process_time() - cpu0
    dbb = durable_bytes(store, path)
    tables = {k: v / n for k, v in table_bytes(store).items()}
    ev = getattr(sysobj, "evidence", None)
    svc.sort()
    q = lambda p: svc[min(len(svc) - 1, int(p / 100 * len(svc)))] / 1e3  # noqa: E731
    res = {"mode": "closed", "system": name, "seed": seed, "n": n, "batch": batch, "throughput_msg_s": n / wall,
           "cpu_us_per_msg": cpu / n * 1e6, "svc_us_p50": q(50), "svc_us_p99": q(99),
           "db_bytes_per_msg": dbb / n, "evidence_bytes_per_msg": (ev.bytes / n) if ev is not None else 0.0,
           "wire_bytes": sum(len(m[2]) for m in msgs) / n, "rss_delta_mb": (proc.memory_info().rss - rss0) / 2 ** 20,
           "payload_bytes_per_msg": tables, "dispositions": dict(sysobj.counts), **env}
    store.close()
    for p in (path, path + "-wal", path + "-shm"):
        if os.path.exists(p):
            os.remove(p)
    return res


class Exclusive:
    """Exclusive (self) time per named component, via wrappers that subtract nested wrapped calls."""

    def __init__(self):
        self.ns: dict = {}
        self.stack: list = []

    def wrap(self, fn, name):
        def wrapped(*a, **kw):
            self.stack.append(0)
            t0 = time.perf_counter_ns()
            try:
                return fn(*a, **kw)
            finally:
                dt = time.perf_counter_ns() - t0
                child = self.stack.pop()
                self.ns[name] = self.ns.get(name, 0) + dt - child
                if self.stack:
                    self.stack[-1] += dt
        return wrapped


def components_run(name, n, batch, seed, tmp):
    import pbti.baselines as bl
    import pbti.verifier as vm
    topo, trust, policy, vkeys, msgs = encode_stream(name, n, seed)
    path = os.path.join(tmp, f"c-{name}-{seed}.db")
    sysobj, store = make(name, trust, policy, vkeys, path)
    env = {"db_fs": env_preflight.mount_of(tmp)["fstype"], "sqlite": env_preflight.sqlite_settings(store.db)}
    x = Exclusive()
    saved = {}

    def patch(mod, attr, label):
        saved[(mod, attr)] = getattr(mod, attr)
        setattr(mod, attr, x.wrap(getattr(mod, attr), label))
    mod = vm if name.startswith("PBTI") else bl
    for attr, label in (("pbti_parse", "parse"), ("plain_parse", "parse"), ("b3_parse", "parse"),
                        ("verify", "signature verification"), ("canonical_bytes", "canonicalization"),
                        ("sha256", "hashing"), ("sha256_hex", "hashing")):
        if hasattr(mod, attr):
            patch(mod, attr, label)
    if hasattr(sysobj, "pdp"):
        sysobj.pdp.evaluate = x.wrap(sysobj.pdp.evaluate, "policy")
        sysobj.pdp.params = x.wrap(sysobj.pdp.params, "policy")
    sysobj.trust.status = x.wrap(sysobj.trust.status, "credential status")
    sysobj.trust.key = x.wrap(sysobj.trust.key, "credential status")
    if getattr(sysobj, "evidence", None) is not None:
        sysobj.evidence.append = x.wrap(sysobj.evidence.append, "evidence log")
        sysobj.evidence.checkpoint = x.wrap(sysobj.evidence.checkpoint, "evidence log")
    for attr in ("put_blob", "append", "put"):
        setattr(store, attr, x.wrap(getattr(store, attr), "store queueing"))
    store.flush = x.wrap(store.flush, "database commit")
    for attr in ("add", "remove", "emit"):
        setattr(sysobj.proc, attr, x.wrap(getattr(sysobj.proc, attr), "lineage and derived data"))
    total = x.wrap(lambda i, t, g, wire: sysobj.ingest(wire, t, meta_for(topo, g, i)), "delivery history and other")
    t0 = time.perf_counter_ns()
    for i, (t, g, wire) in enumerate(msgs):
        total(i, t, g, wire)
        if (i + 1) % batch == 0:
            store.flush()
    sysobj.finalize(msgs[-1][0] + 1_000)
    store.flush()
    wall = time.perf_counter_ns() - t0
    for (mod_, attr), fn in saved.items():
        setattr(mod_, attr, fn)
    store.close()
    for p in (path, path + "-wal", path + "-shm"):
        if os.path.exists(p):
            os.remove(p)
    comp = {k: v / n / 1e3 for k, v in x.ns.items()}
    return {"mode": "components", "system": name, "seed": seed, "n": n, "us_per_msg_total": wall / n / 1e3,
            "us_per_msg": comp, "us_per_msg_unattributed": wall / n / 1e3 - sum(comp.values()), **env}


def producer(name, rate, seconds, seed, out_q, ready, t_start):
    topo = Topology(seed, **TOPO)
    trust, policy, keys, vkeys = build_identity(topo)
    enc = EdgeEncoder(wire_system(name), topo, keys)
    rng = random.Random(seed)
    devs = [(g, j) for g in range(1, topo.n_gw + 1) for j in range(1, topo.dev_per_gw + 1)]
    ready.set()
    while t_start.value == 0:
        time.sleep(0.001)
    t0 = t_start.value
    n = int(rate * seconds)
    step = 1e9 / rate
    for i in range(n):
        due = t0 + int(i * step)
        while True:
            d = due - time.monotonic_ns()
            if d <= 0:
                break
            time.sleep(min(d / 1e9, 0.002))
        g, j = devs[i % len(devs)]
        t_ms = 10_000 + (due - t0) // 1_000_000
        out_q.put((due, t_ms, g, enc.encode(g, j, t_ms, payload(rng, t_ms))))
    out_q.put(None)


def sustained_run(name, rate, seconds, batch, seed, tmp, series_sink=None):
    topo = Topology(seed, **TOPO)
    trust, policy, keys, vkeys = build_identity(topo)
    path = os.path.join(tmp, f"s-{name}-{rate}.db")
    sysobj, store = make(name, trust, policy, vkeys, path)
    env = {"db_fs": env_preflight.mount_of(tmp)["fstype"], "sqlite": env_preflight.sqlite_settings(store.db)}
    ctx = mp.get_context("fork")
    q, ready, t_start = ctx.Queue(), ctx.Event(), ctx.Value("q", 0)
    p = ctx.Process(target=producer, args=(name, rate, seconds, seed, q, ready, t_start))
    p.start()
    ready.wait()
    proc = psutil.Process()
    t0 = time.monotonic_ns() + 200_000_000
    t_start.value = t0
    pending, lat_window, series = [], [], []
    next_sample, last_commit = t0 + 1_000_000_000, t0
    cpu_prev, wall_prev = sum(proc.cpu_times()[:2]), time.monotonic()
    received = committed = 0
    done = False
    all_lat_ms = []
    n_max = int(rate * seconds)
    while not done or pending:
        try:
            item = q.get(timeout=0.002) if not done else None
        except queue_mod.Empty:
            item = False
        if item is None:
            done = True
        elif item:
            due, t_ms, g, wire = item
            sysobj.ingest(wire, t_ms, meta_for(topo, g, received))
            received += 1
            pending.append(due)
        now = time.monotonic_ns()
        if pending and (len(pending) >= batch or now - last_commit > 10_000_000 or done):
            store.flush()
            now = time.monotonic_ns()
            lats = [(now - d) / 1e6 for d in pending]
            lat_window.extend(lats)
            all_lat_ms.extend(lats[:: max(1, len(lats) // 50)])
            committed += len(pending)
            pending.clear()
            last_commit = now
        if now >= next_sample:
            cpu_now, wall_now = sum(proc.cpu_times()[:2]), time.monotonic()
            produced = min(n_max, max(0, int((now - t0) / 1e9 * rate)))
            lat_window.sort()
            qp = lambda pc: lat_window[min(len(lat_window) - 1, int(pc / 100 * len(lat_window)))] if lat_window else None  # noqa: E731
            series.append({"s": round((now - t0) / 1e9, 1), "committed": committed, "backlog": produced - committed,
                           "lat_p50_ms": qp(50), "lat_p95_ms": qp(95), "lat_p99_ms": qp(99),
                           "cpu_pct": 100 * (cpu_now - cpu_prev) / max(1e-9, wall_now - wall_prev),
                           "rss_mb": proc.memory_info().rss / 2 ** 20, "db_mb": db_size(path) / 2 ** 20})
            if series_sink is not None:                  # kept even if the run is interrupted
                series_sink.write(json.dumps(series[-1]) + "\n")
                series_sink.flush()
            cpu_prev, wall_prev, lat_window = cpu_now, wall_now, []
            next_sample += 1_000_000_000
    wall = (time.monotonic_ns() - t0) / 1e9
    p.join()
    dbb = durable_bytes(store, path)
    ev = getattr(sysobj, "evidence", None)
    store.close()
    for f in (path, path + "-wal", path + "-shm"):
        if os.path.exists(f):
            os.remove(f)
    all_lat_ms.sort()
    qa = lambda pc: all_lat_ms[min(len(all_lat_ms) - 1, int(pc / 100 * len(all_lat_ms)))]  # noqa: E731
    return {"mode": "sustained", "system": name, "rate": rate, "seconds": seconds, "batch": batch, "seed": seed,
            "committed": committed, "elapsed_s": wall, "achieved_msg_s": committed / wall,
            "lat_p50_ms": qa(50), "lat_p95_ms": qa(95), "lat_p99_ms": qa(99), "lat_max_ms": all_lat_ms[-1],
            "db_bytes_per_msg": dbb / max(1, committed), "evidence_bytes_per_msg": (ev.bytes / max(1, committed)) if ev else 0,
            "rss_final_mb": series[-1]["rss_mb"] if series else None, "series": series,
            "dispositions": dict(sysobj.counts), **env}


def storage_run(frac, digest_only, n, batch, seed, tmp):
    """Invalid fraction: a third each of tampered signature (REJECT), unauthorized asset (REJECT), stale (QUARANTINE)."""
    topo = Topology(seed, **TOPO)
    trust, policy, keys, vkeys = build_identity(topo)
    enc = EdgeEncoder("PBTI", topo, keys)
    rng = random.Random(seed)
    devs = [(g, j) for g in range(1, topo.n_gw + 1) for j in range(1, topo.dev_per_gw + 1)]
    path = os.path.join(tmp, f"st-{int(frac * 100)}-{int(digest_only)}.db")
    store = DurableStore(path)
    v = PBTIVerifier(trust, policy, vkeys, store=store, cfg=VerifierConfig())
    attach_durability(v, store)
    env = {"db_fs": env_preflight.mount_of(tmp)["fstype"], "sqlite": env_preflight.sqlite_settings(store.db)}
    if digest_only:                                  # rejected inputs are not retained; their evidence record is
        put = store.put_blob
        rejected = set()
        finish = v._finish

        def finish_digest(ev, wire, disp, why, t_prev=0, ann=(), ns="q"):
            if disp == "REJECT":
                rejected.add(ev["w"])
            return finish(ev, wire, disp, why, t_prev, ann, ns)

        def put_blob(ns, digest, data):
            if digest in rejected:
                return False
            return put(ns, digest, data)
        v._finish, store.put_blob = finish_digest, put_blob
    import json as _json
    t = 10_000
    for i in range(n):
        g, j = devs[i % len(devs)]
        t = 10_000 + i * 1
        kind = rng.random()
        wire = enc.encode(g, j, t, payload(rng, t))
        if kind < frac:
            m = _json.loads(wire)
            which = i % 3
            if which == 0:
                m["rsig"] = m["rsig"][:-2] + ("AA" if m["rsig"][-2:] != "AA" else "BB")
                wire = _json.dumps(m, separators=(",", ":")).encode()
            elif which == 1:
                m["obs"]["aid"] = m["obs"]["aid"] + "x"
                wire = _json.dumps(m, separators=(",", ":")).encode()
            else:
                v.ingest(wire, t + 7_200_000, meta_for(topo, g, i))   # arrives two hours late: quarantined
                if (i + 1) % batch == 0:
                    store.flush()
                continue
        v.ingest(wire, t, meta_for(topo, g, i))
        if (i + 1) % batch == 0:
            store.flush()
    v.finalize(t + 7_300_000)
    store.flush()
    dbb = durable_bytes(store, path)
    tables = {k: v_ / n for k, v_ in table_bytes(store).items()}
    a = audit_pbti(v, replay=True)
    res = {"mode": "storage", "invalid_fraction": frac, "digest_only_rejects": digest_only, "n": n,
           "db_bytes_per_received": dbb / n, "payload_bytes_per_received": tables,
           "dispositions": dict(v.counts), "audit_pass": a["pass"],
           "audit_findings": a["findings"], **env}
    store.close()
    for f in (path, path + "-wal", path + "-shm"):
        if os.path.exists(f):
            os.remove(f)
    return res


def host():
    cpu = ""
    try:
        cpu = [ln for ln in open("/proc/cpuinfo") if ln.startswith("model name")][0].split(":")[1].strip()
    except OSError:
        pass
    return {"cpu": cpu, "logical_cpus": os.cpu_count(), "ram_gb": round(psutil.virtual_memory().total / 2 ** 30, 2),
            "platform": platform.platform(), "python": sys.version.split()[0],
            "loadavg_start": os.getloadavg()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["closed", "components", "sustained", "storage"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--system", default="PBTI")
    ap.add_argument("--rate", type=float, default=1000)
    ap.add_argument("--seconds", type=float, default=900)
    ap.add_argument("--n", type=int, default=20_000)
    ap.add_argument("--batch", type=int, default=200)
    ap.add_argument("--reps", type=int, default=7)
    ap.add_argument("--seed", type=int, default=1)                  # sustained mode (AMENDMENT_04 repeats)
    a = ap.parse_args()
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="pbti-perf-")
    env_preflight.require_disk_backed(tmp)
    with open(out, "a") as fh:
        fh.write(json.dumps({"host": host(), "args": vars(a), "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                             "env": env_preflight.env_record(tmp, ROOT)}) + "\n")
        fh.flush()

        def emit(r):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            print({k: v for k, v in r.items() if k not in ("series",)}, flush=True)
        if a.mode == "closed":
            for rep in range(1, a.reps + 1):
                order = list(SYSTEMS)
                random.Random(rep).shuffle(order)
                for s in order:
                    emit(dict(closed_run(s, a.n, a.batch, rep, tmp), rep=rep))
        elif a.mode == "components":
            for rep in range(1, min(a.reps, 3) + 1):
                for s in ("B2", "B3", "PBTI", "PBTI-blobs"):
                    emit(dict(components_run(s, a.n, a.batch, rep, tmp), rep=rep))
        elif a.mode == "sustained":
            with open(out.with_name(out.stem + ".series"), "w") as sink:
                emit(sustained_run(a.system, a.rate, a.seconds, a.batch, a.seed, tmp, series_sink=sink))
        else:
            for frac in (0.0, 0.1, 0.5, 0.9):
                for digest_only in (False, True):
                    emit(storage_run(frac, digest_only, a.n, a.batch, 1, tmp))


if __name__ == "__main__":
    main()
