#!/usr/bin/env python3
"""E11-11n (AMENDMENT_01, revised by AMENDMENT_02 before its first run; exploratory): what causes the latency stalls
in the PBTI sustained run?

Runs perf_durable.sustained_run (PBTI, 1000 msg/s, development seed 101) and records every garbage collection
(gc.callbacks) and every ingest or commit call slower than 100 ms, with its CPU time and page faults.  Arm "default"
keeps Python's collector as in the measured runs; arm "nogc" disables the cyclic collector in the verifier process only
(a causal check, not a reported configuration) and afterwards counts the unreachable objects a full collection finds.

A stall onset is the first second of a run of seconds with p99 latency above 300 ms, after the first 30 s.  Its size is
the backlog at the onset divided by the rate.  It is attributed to a cause if one event of that cause, lasting at least
100 ms and at least half the stall size, started in the 2.5 s before the onset.

Every second also gets a time budget (messages, time inside ingest and commit, time inside collections, CPU time of
ingest), so a stall with no single slow call can still be located.

usage: python3 experiments/v11/gc_diagnostic.py --out results/v11/perf_disk/gc_diagnostic.json [--seconds 300]
"""
from __future__ import annotations

import argparse
import gc
import json
import multiprocessing as mp
import resource
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import env_preflight                 # noqa: E402
import perf_durable as pd            # noqa: E402

SPIKE_MS = 300.0
SLOW_MS = 100.0
SEED = 101                           # development seed (AMENDMENT_02 section 4)


class Sink:
    """Series sink that remembers when each per-second sample was written."""

    def __init__(self):
        self.rows = []

    def write(self, s):
        self.rows.append((time.monotonic_ns(), json.loads(s)))

    def flush(self):
        pass


def producer_with_gc(*args):
    """The load generator keeps the collector on in every arm; only the verifier process differs."""
    gc.enable()
    return ORIGINAL_PRODUCER(*args)


ORIGINAL_PRODUCER = pd.producer


def stall_onsets(series, rate):
    spikes = [x for x in series if x["s"] > 30 and x["lat_p99_ms"] and x["lat_p99_ms"] > SPIKE_MS]
    onsets, prev = [], None
    for x in spikes:
        if prev is None or x["s"] - prev > 2:
            onsets.append({"s": x["s"], "size_ms": round(1000 * x["backlog"] / rate, 1),
                           "p99_ms": round(x["lat_p99_ms"], 1)})
        prev = x["s"]
    return onsets


def attributed(onsets, events):
    """events: (start_s, duration_ms).  Returns the onset times explained by at least one event."""
    out = []
    for o in onsets:
        need = max(SLOW_MS, o["size_ms"] / 2)
        if any(o["s"] - 2.5 <= t <= o["s"] and d >= need for t, d in events):
            out.append(o["s"])
    return out


def arm(name: str, rate: float, seconds: float, conn) -> None:
    events, slow, started = [], [], {}
    budget: dict = {}                      # absolute second -> [messages, ingest ms, commit ms, gc ms, ingest cpu ms]

    def bucket(t_ns):
        return budget.setdefault(t_ns // 1_000_000_000, [0, 0.0, 0.0, 0.0, 0.0])

    def on_gc(phase, info):
        if phase == "start":
            started["t"] = time.monotonic_ns()
        elif "t" in started:
            d = (time.monotonic_ns() - started["t"]) / 1e6
            events.append((started["t"], info.get("generation"), d, info.get("collected", 0)))
            bucket(started["t"])[3] += d

    def timed(fn, kind):
        def wrapped(*a, **kw):
            ru0 = resource.getrusage(resource.RUSAGE_SELF)
            c0, t0 = time.thread_time_ns(), time.monotonic_ns()
            out = fn(*a, **kw)
            d = (time.monotonic_ns() - t0) / 1e6
            cpu = (time.thread_time_ns() - c0) / 1e6
            b = bucket(t0)
            if kind == "ingest":
                b[0] += 1
                b[1] += d
                b[4] += cpu
            else:
                b[2] += d
            if d >= SLOW_MS:
                ru = resource.getrusage(resource.RUSAGE_SELF)
                slow.append((t0, kind, d, cpu, ru.ru_minflt - ru0.ru_minflt, ru.ru_majflt - ru0.ru_majflt))
            return out
        return wrapped

    make = pd.make

    def timed_make(*a):
        sysobj, store = make(*a)
        sysobj.ingest = timed(sysobj.ingest, "ingest")
        store.flush = timed(store.flush, "commit")
        return sysobj, store

    pd.make = timed_make
    pd.producer = producer_with_gc
    tmp = tempfile.mkdtemp(prefix="pbti-gcdiag-")
    env_preflight.require_disk_backed(tmp)
    sink = Sink()
    gc.callbacks.append(on_gc)
    if name == "nogc":
        gc.disable()
    r = pd.sustained_run("PBTI", rate, seconds, 200, SEED, tmp, series_sink=sink)
    gc.callbacks.remove(on_gc)
    unreachable = None
    if name == "nogc":
        gc.enable()
        t = time.monotonic()
        unreachable = {"objects": gc.collect(), "collect_s": round(time.monotonic() - t, 2)}
    t0 = sink.rows[0][0] - sink.rows[0][1]["s"] * 1e9
    rel = lambda t: round((t - t0) / 1e9, 2)  # noqa: E731
    series = [{k: x[k] for k in ("s", "lat_p50_ms", "lat_p99_ms", "backlog", "cpu_pct", "rss_mb", "db_mb")}
              for _, x in sink.rows]
    onsets = stall_onsets(series, rate)
    gc_events = [(rel(t), d) for t, _, d, _ in events]
    by_kind = {k: [(rel(t), d) for t, kk, d, _, _, _ in slow if kk == k] for k in ("ingest", "commit")}
    overlaps_gc = lambda t, d: any(t0_ <= rel(t) + d / 1000 and rel(t) <= t0_ + d_ / 1000 for t0_, d_ in gc_events)  # noqa: E731
    by_kind["ingest without collection"] = [(rel(t), d) for t, kk, d, _, _, _ in slow
                                            if kk == "ingest" and not overlaps_gc(t, d)]
    by_gen = {}
    for _, g, d, n in events:
        e = by_gen.setdefault(str(g), {"count": 0, "max_ms": 0.0, "total_ms": 0.0, "collected": 0})
        e["count"] += 1
        e["max_ms"] = max(e["max_ms"], round(d, 1))
        e["total_ms"] = round(e["total_ms"] + d, 1)
        e["collected"] += n
    ru = resource.getrusage(resource.RUSAGE_SELF)
    seconds_budget = [{"s_start": rel(k * 10 ** 9), "messages": v[0], "ingest_ms": round(v[1], 1),
                       "commit_ms": round(v[2], 1), "gc_ms": round(v[3], 1), "ingest_cpu_ms": round(v[4], 1)}
                      for k, v in sorted(budget.items())]
    onset_budget = []
    for o in onsets:
        w = [b for b in seconds_budget if o["s"] - 3 < b["s_start"] < o["s"]]
        n = sum(b["messages"] for b in w)
        onset_budget.append({"s": o["s"], "size_ms": o["size_ms"], "window_s": len(w), "messages": n,
                             **{k: round(sum(b[k] for b in w), 1) for k in ("ingest_ms", "commit_ms", "gc_ms",
                                                                            "ingest_cpu_ms")},
                             "ingest_ms_per_message": round(sum(b["ingest_ms"] for b in w) / n, 3) if n else None})
    conn.send({"arm": name, "seed": SEED, "rate": rate, "seconds": seconds, "committed": r["committed"],
               "achieved_msg_s": r["achieved_msg_s"], "lat_p50_ms": r["lat_p50_ms"], "lat_p95_ms": r["lat_p95_ms"],
               "lat_p99_ms": r["lat_p99_ms"], "lat_max_ms": r["lat_max_ms"], "rss_final_mb": r["rss_final_mb"],
               "dispositions": r["dispositions"], "verifier_major_faults": ru.ru_majflt,
               "gc_by_generation": by_gen, "gc_over_100ms": [(t, round(d, 1)) for t, d in gc_events if d >= SLOW_MS],
               "slow_calls": [(rel(t), k, round(d, 1), round(c, 1), mn, mj) for t, k, d, c, mn, mj in slow],
               "stall_onsets": onsets, "onsets_attributed_to_gc": attributed(onsets, gc_events),
               "onsets_attributed": {k: attributed(onsets, v) for k, v in by_kind.items()},
               "unreachable_after_run": unreachable, "series": series, "seconds_budget": seconds_budget,
               "onset_budget": onset_budget})
    conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--rate", type=float, default=1000)
    ap.add_argument("--seconds", type=float, default=300)
    a = ap.parse_args()
    res = {"host": pd.host(), "env": env_preflight.env_record(tempfile.gettempdir(), ROOT),
           "gc_threshold": gc.get_threshold(), "python": sys.version, "arms": []}
    ctx = mp.get_context("fork")
    for name in ("default", "nogc"):
        recv, send = ctx.Pipe(duplex=False)
        p = ctx.Process(target=arm, args=(name, a.rate, a.seconds, send))
        p.start()
        send.close()
        out = recv.recv()
        p.join()
        res["arms"].append(out)
        print(name, {k: out[k] for k in ("lat_p50_ms", "lat_p99_ms", "lat_max_ms", "rss_final_mb", "gc_by_generation",
                                          "stall_onsets", "onsets_attributed_to_gc", "onsets_attributed", "onset_budget",
                                          "unreachable_after_run")}, flush=True)
    d, n = res["arms"]
    share = len(d["onsets_attributed_to_gc"]) / len(d["stall_onsets"]) if d["stall_onsets"] else None
    res["decision"] = {"default_onsets": len(d["stall_onsets"]), "share_attributed_to_gc": share,
                       "nogc_onsets": len(n["stall_onsets"]),
                       "run_E11_11o": share is not None and share >= 0.8
                       and len(n["stall_onsets"]) < len(d["stall_onsets"]) / 2}
    print("decision", res["decision"], flush=True)
    Path(a.out).write_text(json.dumps(res, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
