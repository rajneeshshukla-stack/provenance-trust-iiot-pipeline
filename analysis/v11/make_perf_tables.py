#!/usr/bin/env python3
"""Performance tables and summary values from the disk-backed E11-11 measurements (AMENDMENT_01).

usage: python3 analysis/v11/make_perf_tables.py TABLE_OUT_DIR [--perf DIR] [--host DIR] [--sync FILE]
                                                [--linux-worker] [--host-phrase TEXT]
reads  results/v11/perf_disk/ (or --perf) and the host records: ../../05_Raw_Results/ (the authors' raw-results folder)
       or, when that folder is absent, the copies in results/v11/host_evidence/ (or --host: the folder holding R3_disk/
       and R6_spread/; --sync: the E11-11m sync-call counts)
writes TABLE_OUT_DIR/*.tex and summary.json in the measurement folder
--linux-worker: the measurements come from the native Linux worker of Amendment 08 (environment B), whose section 5
       definitions apply: the processor speed is recorded only where cpufreq is exposed (an empty value makes the speed
       criterion of Amendment 04 not determinable, never a disturbance), and the page-file form of the paging rule is
       swap activity, which must be 0.  --host-phrase names the host in the captions (default "one laptop").
All medians over repetitions.  Fails if a required file or cell is missing, a run was not disk-backed where it must
be, a message was not accepted in an all-valid workload, or a storage or audit claim is false.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PERF = ROOT / "results" / "v11" / "perf_disk"
RAW = ROOT.parents[1] / "05_Raw_Results"
if not RAW.is_dir():                                   # a clone or release: the copies kept in the repository
    RAW = ROOT / "results" / "v11" / "host_evidence"
SYNC = RAW / "E11-11m_sync_calls.jsonl"
HOST_MONITOR = RAW / "R3_disk"
SPREAD_PROVENANCE = RAW / "R6_spread" / "provenance"                                   # E11-11s
PROVENANCE = HOST_MONITOR / "provenance"
PROVENANCE_NAMES = {"PBTI_1000": "sust_pbti1000", "B2_1000": "sust_b2_1000", "PBTI_500": "sust_pbti500",
                    "PBTI_over": "sust_pbtiover", "PBTI_900": "sustained_PBTI_900", "B2_900": "sustained_B2_900"}
LABEL = {"B1": "B1", "B2": "B2", "B3": "B3", "B4": "B4", "PBTI": "PBTI", "PBTI-blobs": "PBTI, blobs only"}
SYSTEMS = ("B1", "B2", "B3", "B4", "PBTI-blobs", "PBTI")
HOST_PHRASE = "one laptop"                          # environment A unless configured (Amendment 08)
LINUX_WORKER = False


def configure(argv: list) -> Path:
    """Command line: the table folder, then the options of the module docstring."""
    global PERF, SYNC, HOST_MONITOR, SPREAD_PROVENANCE, PROVENANCE, HOST_PHRASE, LINUX_WORKER
    import argparse
    ap = argparse.ArgumentParser(description="Performance tables and summary values (see the module docstring)")
    ap.add_argument("out")
    ap.add_argument("--perf")
    ap.add_argument("--host")
    ap.add_argument("--sync")
    ap.add_argument("--linux-worker", action="store_true")
    ap.add_argument("--host-phrase")
    a = ap.parse_args(argv)
    if a.perf:
        PERF = Path(a.perf)
    if a.host:
        HOST_MONITOR = Path(a.host) / "R3_disk"
        SPREAD_PROVENANCE = Path(a.host) / "R6_spread" / "provenance"
        PROVENANCE = HOST_MONITOR / "provenance"
    if a.sync:
        SYNC = Path(a.sync)
    LINUX_WORKER = a.linux_worker
    if a.host_phrase:
        HOST_PHRASE = a.host_phrase
    return Path(a.out)


def rows(name: str) -> list:
    out = []
    for line in (PERF / name).read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            if "host" not in r:
                out.append(r)
    return out


def header(name: str) -> dict:
    return json.loads((PERF / name).read_text(encoding="utf-8").splitlines()[0])


def med(xs): return statistics.median(xs)
def f0(x): return f"{x:,.0f}".replace(",", "{,}")
def f1(x): return f"{x:.1f}"
def f2(x): return f"{x:.2f}"


def disk_only(rs: list, name: str) -> list:
    bad = {r.get("db_fs") for r in rs} - {"ext4"}
    if bad:
        raise SystemExit(f"{name}: rows on {bad}, expected ext4")
    return rs


def accepted(rs: list, name: str) -> list:
    for r in rs:
        d = r.get("dispositions", {})
        if d and any(not k.startswith("ACCEPT") for k in d):
            raise SystemExit(f"{name}: not every message accepted: {d}")
    return rs


def table(label, caption, cols, head, body, wide=False):
    env = "table*" if wide else "table"
    lines = [b if b.startswith("\\") else b + "\\\\" for b in body]
    return "\n".join([f"\\begin{{{env}}}[!t]", f"\\caption{{{caption}\\label{{{label}}}}}", "\\centering\\footnotesize",
                      f"\\begin{{tabular}}{{{cols}}}", "\\toprule", head + "\\\\", "\\midrule", *lines, "\\bottomrule",
                      "\\end{tabular}", f"\\end{{{env}}}", ""])


def by_system(rs):
    out = defaultdict(list)
    for r in rs:
        out[r["system"]].append(r)
    return out


def closed_summary() -> tuple[dict, dict]:
    disk = by_system(accepted(disk_only(rows("closed.jsonl"), "closed"), "closed"))
    ram = by_system(accepted(rows("ab_ram_closed.jsonl"), "ab_ram_closed"))
    out, ab = {}, {}
    for s in SYSTEMS:
        rs, rm = disk[s], ram[s]
        if len(rs) < 7 or len(rm) < 7:
            raise SystemExit(f"closed: {len(rs)} disk and {len(rm)} RAM repetitions for {s}")
        if {r["db_fs"] for r in rm} != {"tmpfs"}:
            raise SystemExit(f"ab_ram_closed: {s} not on tmpfs")
        keys = ("throughput_msg_s", "cpu_us_per_msg", "svc_us_p50", "svc_us_p99", "db_bytes_per_msg", "wire_bytes",
                "peak_rss_mb", "write_bytes_mb", "system_cpu_s")
        out[s] = {k: med([r[k] for r in rs]) for k in keys}
        out[s]["throughput_min"] = min(r["throughput_msg_s"] for r in rs)
        out[s]["throughput_max"] = max(r["throughput_msg_s"] for r in rs)
        out[s]["cpu_share"] = med([r["cpu_us_per_msg"] * r["throughput_msg_s"] / 1e6 for r in rs])
        out[s]["rss_growth_kb_per_msg"] = med([r["rss_delta_mb"] * 1024 / r["n"] for r in rs])
        out[s]["gb_per_day_at_1000"] = out[s]["db_bytes_per_msg"] * 1000 * 86400 / 1e9
        pairs = {r["rep"]: r["throughput_msg_s"] for r in rm}
        ratios = [r["throughput_msg_s"] / pairs[r["rep"]] for r in rs]
        ab[s] = {"ram_throughput_msg_s": med([r["throughput_msg_s"] for r in rm]),
                 "disk_over_ram_median": med(ratios), "disk_over_ram_min": min(ratios), "disk_over_ram_max": max(ratios),
                 "ram_cpu_share": med([r["cpu_us_per_msg"] * r["throughput_msg_s"] / 1e6 for r in rm]),
                 "ram_svc_us_p99": med([r["svc_us_p99"] for r in rm]),
                 "ram_db_bytes_per_msg": med([r["db_bytes_per_msg"] for r in rm]),
                 "ram_write_bytes_mb": med([r["write_bytes_mb"] for r in rm])}
    return out, ab


COMPONENT_ORDER = ["signature verification", "canonicalization", "hashing", "parse", "policy", "credential status",
                   "evidence log", "lineage and derived data", "store queueing", "database commit",
                   "delivery history and other"]
COMPONENT_SYSTEMS = ["B2", "B3", "PBTI-blobs", "PBTI"]


def components(name: str) -> tuple[dict, dict, int]:
    by = by_system(rows(name))
    vals = {s: {c: med([r["us_per_msg"].get(c, 0.0) for r in by[s]]) for c in COMPONENT_ORDER}
            for s in COMPONENT_SYSTEMS}
    total = {s: med([r["us_per_msg_total"] for r in by[s]]) for s in COMPONENT_SYSTEMS}
    reps = min(len(by[s]) for s in COMPONENT_SYSTEMS)
    if reps < 3:
        raise SystemExit(f"{name}: fewer than 3 repetitions")
    return vals, total, reps


def components_table(closed: dict) -> tuple[str, dict]:
    disk_only(rows("components.jsonl"), "components")
    vals, total, reps = components("components.jsonl")
    ram_vals, ram_total, _ = components("ab_ram_components.jsonl")
    body = [f"{c[0].upper() + c[1:]} & " + " & ".join(f1(vals[s][c]) for s in COMPONENT_SYSTEMS)
            for c in COMPONENT_ORDER]
    body.append("\\midrule")
    body.append("Total per message ($\\mu$s, component run) & " + " & ".join(f1(total[s]) for s in COMPONENT_SYSTEMS))
    body.append("Closed-loop throughput (messages/s) & " +
                " & ".join(f0(closed[s]["throughput_msg_s"]) for s in COMPONENT_SYSTEMS))
    body.append("Durable bytes per message & " +
                " & ".join(f0(closed[s]["db_bytes_per_msg"]) for s in COMPONENT_SYSTEMS))
    cap = ("Per-component exclusive time (microseconds per message), closed-loop throughput and durable bytes with "
           "the same persistence settings (SQLite WAL, \\texttt{synchronous=NORMAL}, commit every 200 messages; "
           f"medians of {reps} component and 7 throughput repetitions, databases on disk, {HOST_PHRASE}). PBTI blobs "
           "only: the persistence measured in the previous version. ")
    head = "\\textbf{Component} & \\textbf{B2} & \\textbf{B3} & \\textbf{PBTI blobs} & \\textbf{PBTI}"
    tex = table("tab:components", cap, "@{}lrrrr@{}", head, body)
    tex = tex.replace("\\centering\\footnotesize\n", "\\centering\\footnotesize\n\\setlength{\\tabcolsep}{3pt}\n")
    return tex, {"components": vals, "total_us": total, "ram_components": ram_vals, "ram_total_us": ram_total}


def ab_table(closed: dict, ab: dict, comp: dict, sync: dict) -> str:
    body = []
    for s in SYSTEMS:
        c, a = closed[s], ab[s]
        body.append(f"{LABEL[s]} & {f0(a['ram_throughput_msg_s'])} & {f0(c['throughput_msg_s'])} & "
                    f"{f2(a['disk_over_ram_median'])} ({f2(a['disk_over_ram_min'])}--{f2(a['disk_over_ram_max'])}) & "
                    f"{f2(a['ram_cpu_share'])} & {f2(c['cpu_share'])} & {f0(sync[s])}")
    cap = ("RAM-backed against disk-backed databases, paired and interleaved runs (7 repetitions; exploratory). "
           "Ratio: disk over RAM throughput within a repetition, median (range). CPU: processor time over wall time. "
           "Syncs: \\texttt{fdatasync} and \\texttt{fsync} calls in one 20{,}000-message run on disk (no call on any "
           "commit; SQLite syncs around checkpoints). ")
    head = ("\\textbf{System} & \\textbf{RAM} & \\textbf{Disk} & \\textbf{Disk/RAM} & \\textbf{CPU RAM} & "
            "\\textbf{CPU disk} & \\textbf{Syncs}\\\\\n & (msg/s) & (msg/s) & & & &")
    return table("tab:S61", cap, "@{}lrrrrrr@{}", head, body, wide=True)


def slope(xs, ys):
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)


SUSTAINED = [("PBTI_1000", "sustained_PBTI_1000.jsonl"), ("B2_1000", "sustained_B2_1000.jsonl"),
             ("PBTI_500", "sustained_PBTI_500.jsonl"), ("PBTI_over", "sustained_PBTI_over.jsonl"),
             ("PBTI_900", "sustained_PBTI_900.jsonl"), ("B2_900", "sustained_B2_900.jsonl")]   # AMENDMENT_02 s8


def sustained() -> tuple[str, dict]:
    body, out = [], {}
    for key, name in SUSTAINED:
        if key.endswith("_900") and not (PERF / name).exists():               # E11-11q, Round 4
            continue
        (r,) = accepted(disk_only(rows(name), name), name)
        s = r["series"]
        steady = [x for x in s if x["s"] > 30]                              # skip the first 30 s
        if len(s) < 0.95 * r["seconds"]:
            raise SystemExit(f"{name}: only {len(s)} samples for {r['seconds']} s")
        third = max(1, len(steady) // 3)
        first, last = steady[:third], steady[-third:]
        p50a, p50b = med([x["lat_p50_ms"] for x in first]), med([x["lat_p50_ms"] for x in last])
        o = {k: r[k] for k in ("rate", "seconds", "committed", "achieved_msg_s", "lat_p50_ms", "lat_p95_ms",
                               "lat_p99_ms", "lat_max_ms", "db_bytes_per_msg")}
        o.update(backlog_max=max(x["backlog"] for x in steady), backlog_end=s[-1]["backlog"],
                 backlog_slope_msg_s=slope([x["s"] for x in steady], [x["backlog"] for x in steady]),
                 cpu_pct_median=med([x["cpu_pct"] for x in steady]), rss_final_mb=r["rss_final_mb"],
                 db_final_gb=s[-1]["db_mb"] * 2 ** 20 / 1e9, lat_p50_first_third_ms=p50a, lat_p50_last_third_ms=p50b,
                 rss_kb_per_msg=slope([x["committed"] for x in steady], [x["rss_mb"] * 1024 for x in steady]))
        o["minutes_to_8gb_at_rate"] = 8 * 1024 * 1024 / (o["rss_kb_per_msg"] * r["rate"]) / 60
        at_end = min(s, key=lambda x: abs(x["s"] - r["seconds"]))            # commits while load was still offered
        o["offered_phase_msg_s"] = at_end["committed"] / at_end["s"]
        drain = r["elapsed_s"] - at_end["s"]                                  # backlog only, after the load stopped
        o["drain_msg_s"] = (r["committed"] - at_end["committed"]) / drain if drain > 10 else None
        prov = json.loads((PROVENANCE / f"{PROVENANCE_NAMES[key]}.provenance.json").read_text(encoding="utf-8"))
        if prov["status"] != "success" or prov.get("ram_backed_databases"):
            raise SystemExit(f"{key}: provenance {prov['status']}")
        o["device_written_kb_per_msg"] = prov["disk_written_mb"] * 1000 / r["committed"]     # all writes to the disk
        o["guest_swap_mb_max"] = prov["max_swap_used_mb"]
        o["paging_flag"] = (prov.get("guest_paging") or {}).get("flagged")                   # None: not measured
        out[key] = o
        body.append(f"{LABEL[r['system']]} & {f0(r['rate'])} & {f0(r['seconds'])} & {f0(o['offered_phase_msg_s'])} & "
                    f"{f1(r['lat_p50_ms'])} & {f1(r['lat_p99_ms'])} & {f0(o['backlog_max'])} & "
                    f"{f0(o['backlog_end'])} & {f0(o['cpu_pct_median'])} & {f0(r['rss_final_mb'])} & "
                    f"{f1(o['rss_kb_per_msg'])} & {f2(o['db_final_gb'])}")
    cap = ("Sustained open-loop runs on disk (one producer process, one verifier, commit every 200 messages or 10 ms; "
           "one run per condition). Achieved: commits per second while load was offered. Backlog: produced but "
           "uncommitted messages, maximum after the first 30 s and when the run ended, after any backlog had drained "
           "(latencies include that drain). CPU: median of the verifier process (100 = one core). RSS: resident memory "
           "at the end and its growth per committed message. DB: database with write-ahead log at the end (GB = $10^9$ bytes). ")
    head = ("\\textbf{System} & \\textbf{Offered} & \\textbf{Time} & \\textbf{Achieved} & \\textbf{p50} & "
            "\\textbf{p99} & \\textbf{Backlog} & \\textbf{End} & \\textbf{CPU} & \\textbf{RSS} & \\textbf{RSS/msg} & "
            "\\textbf{DB}\\\\\n & (msg/s) & (s) & (msg/s) & (ms) & (ms) & max (msg) & (msg) & (\\%) & (MiB) & (KiB) & "
            "(GB)")
    return table("tab:S58", cap, "@{}lrrrrrrrrrrr@{}", head, body, wide=True), out


def storage() -> tuple[str, dict]:
    body, out = [], {}
    for r in disk_only(rows("storage.jsonl"), "storage"):
        key = f"{int(r['invalid_fraction'] * 100)}{'d' if r['digest_only_rejects'] else ''}"
        out[key] = {"db_bytes": r["db_bytes_per_received"], "audit_pass": r["audit_pass"]}
        disp = r["dispositions"]
        body.append(f"{int(r['invalid_fraction'] * 100)}\\% & {'digest only' if r['digest_only_rejects'] else 'retained'}"
                    f" & {f0(r['db_bytes_per_received'])} & {f0(sum(v for k, v in disp.items() if k.startswith('REJECT')))}"
                    f" & {f0(sum(v for k, v in disp.items() if k.startswith('QUARANTINE')))} & "
                    f"{'passed' if r['audit_pass'] else 'failed'}")
    if len(out) != 8:
        raise SystemExit(f"storage: {len(out)} cells instead of 8")
    full = [v for k, v in out.items() if not k.endswith("d")]
    digest = [v for k, v in out.items() if k.endswith("d") and k != "0d"]
    if not all(v["audit_pass"] for v in full):
        raise SystemExit("storage: an audit failed with retained inputs: rewrite the retention text")
    if any(v["audit_pass"] for v in digest):
        raise SystemExit("storage: digest-only retention passed an audit: rewrite the retention text")
    cap = ("Durable bytes per received message with invalid traffic (a third each of tampered signatures, "
           "unauthorized assets and stale messages), with rejected inputs retained or kept as digests only, and the "
           "independent audit including decision replay. ")
    head = ("\\textbf{Invalid} & \\textbf{Rejected inputs} & \\textbf{Stored (B/msg)} & \\textbf{Rejected (msg)} & "
            "\\textbf{Quarantined (msg)} & \\textbf{Audit}")
    return table("tab:S59", cap, "@{}llrrrr@{}", head, body), out


DEFINITIONS = [("harness_main_file_after_checkpoint", "Main file after WAL checkpoint (reported)"),
               ("db_plus_wal_plus_shm_before_checkpoint", "Database, WAL and shared memory before checkpoint"),
               ("allocated_blocks_after_close", "Allocated disk blocks after close"),
               ("used_pages_dbstat", "Used pages by table and index (dbstat)"),
               ("logical_payload", "Logical payload of the stored rows")]


def storage_definitions(closed: dict) -> tuple[str, dict]:
    by = {r["system"]: r for r in disk_only(rows("storage_verify.jsonl"), "storage_verify")}
    bad = [(s, k) for s, r in by.items() for k, ok in r["checks"].items() if not ok]
    if bad:
        raise SystemExit(f"storage accounting checks failed: {bad}")
    body, out = [], {}
    for key, label in DEFINITIONS:
        v = {s: by[s]["bytes_per_msg"][key] for s in SYSTEMS}
        out[key] = dict(v, ratio_pbti_b2=v["PBTI"] / v["B2"], ratio_blobs_b2=v["PBTI-blobs"] / v["B2"])
        body.append(f"{label} & {f0(v['B2'])} & {f0(v['PBTI-blobs'])} & {f0(v['PBTI'])} & "
                    f"{f2(v['PBTI'] / v['B2'])}")
    harness = by["PBTI"]["bytes_per_msg"]["harness_main_file_after_checkpoint"]
    if abs(harness - closed["PBTI"]["db_bytes_per_msg"]) / harness > 0.01:
        raise SystemExit("storage accounting disagrees with the closed-loop harness by more than 1 %")
    cap = ("Stored bytes per message for one 20{,}000-message closed-loop run, by several definitions. All components "
           "that hold data after a checkpoint are in the main file (tables, indexes, evidence log, checkpoints, "
           "registry and current values); the WAL is emptied and the shared-memory index holds no data. ")
    head = ("\\textbf{Definition} & \\textbf{B2} & \\textbf{PBTI blobs} & \\textbf{PBTI} & \\textbf{PBTI/B2}")
    return table("tab:S62", cap, "@{}lrrrr@{}", head, body), out


FIELDS = (4, 16, 64, 192)


def payload() -> tuple[str, dict]:
    closed = disk_only(rows("payload_closed.jsonl"), "payload_closed")
    accepted(closed, "payload_closed")
    comps = disk_only(rows("payload_components.jsonl"), "payload_components")
    by = defaultdict(list)
    for r in closed:
        by[(r["system"], r["fields"])].append(r)
    cby = defaultdict(list)
    for r in comps:
        cby[(r["system"], r["fields"])].append(r)
    body, out = [], {}
    for k in FIELDS:
        m = {s: {q: med([r[q] for r in by[(s, k)]]) for q in ("throughput_msg_s", "wire_bytes", "db_bytes_per_msg",
                                                            "svc_us_p99")} for s in ("B2", "PBTI-blobs", "PBTI")}
        if min(len(by[(s, k)]) for s in ("B2", "PBTI")) < 5:
            raise SystemExit(f"payload k={k}: fewer than 5 repetitions")
        share = {c: med([r["us_per_msg"].get(c, 0.0) / r["us_per_msg_total"] for r in cby[("PBTI", k)]]) * 100
                 for c in ("signature verification", "canonicalization")}
        o = {"wire_b2": m["B2"]["wire_bytes"], "wire_pbti": m["PBTI"]["wire_bytes"],
             "thr_b2": m["B2"]["throughput_msg_s"], "thr_pbti": m["PBTI"]["throughput_msg_s"],
             "thr_ratio": m["PBTI"]["throughput_msg_s"] / m["B2"]["throughput_msg_s"],
             "bytes_b2": m["B2"]["db_bytes_per_msg"], "bytes_pbti": m["PBTI"]["db_bytes_per_msg"],
             "bytes_ratio": m["PBTI"]["db_bytes_per_msg"] / m["B2"]["db_bytes_per_msg"],
             "sig_share_pct": share["signature verification"], "canon_share_pct": share["canonicalization"]}
        out[str(k)] = o
        body.append(f"{k} & {f0(o['wire_b2'])} & {f0(o['wire_pbti'])} & {f0(o['thr_b2'])} & {f0(o['thr_pbti'])} & "
                    f"{f2(o['thr_ratio'])} & {f2(o['bytes_ratio'])} & {f0(o['sig_share_pct'])} & "
                    f"{f0(o['canon_share_pct'])}")
    cap = ("Payload-size variation: $k$ numeric payload fields per message ($k=4$ is the standard payload), "
           "closed loop on disk, medians of 5 repetitions; PBTI's time shares from the component measurement. "
           "Messages above 4{,}096 bytes are rejected by the envelope, which bounds $k$. ")
    head = ("\\textbf{$k$} & \\textbf{Wire B2} & \\textbf{Wire PBTI} & \\textbf{B2} & \\textbf{PBTI} & "
            "\\textbf{PBTI/B2} & \\textbf{Bytes} & \\textbf{Sig.} & \\textbf{Canon.}\\\\\n"
            " & (B) & (B) & (msg/s) & (msg/s) & thr. & ratio & (\\%) & (\\%)")
    return table("tab:S63", cap, "@{}rrrrrrrrr@{}", head, body, wide=True), out


def mqtt() -> tuple[str, dict]:
    body, out = [], {}
    for name, label_suffix in (("mqtt_durable.jsonl", ""), ("mqtt_blobs.jsonl", ", blobs only")):
        by = defaultdict(list)
        for r in rows(name):
            if "error" in r:
                raise SystemExit(f"{name}: failed run {r}")
            by[(r["system"], r["rate"])].append(r)
        for (s, rate), rs in sorted(by.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            if len(rs) < 20:
                raise SystemExit(f"{name}: {len(rs)} repetitions for {s} at {rate}")
            m = {k: med([r[k] for r in rs]) for k in ("lat_ms_p50", "lat_ms_p99", "throughput_msg_s",
                                                      "db_bytes_per_msg", "verifier_cpu_us_per_msg", "lost",
                                                      "queue_depth_max", "achieved_rate", "publisher_cpu_us_per_msg",
                                                      "queue_depth_mean", "broker_cpu_us_per_msg")}
            m["reps"] = len(rs)
            m["p50_min"], m["p50_max"] = min(r["lat_ms_p50"] for r in rs), max(r["lat_ms_p50"] for r in rs)
            m["keeps_up"] = m["throughput_msg_s"] >= 0.99 * rate                # Amendment 01's criterion
            key = f"{s}{'-blobs' if label_suffix else ''}_{int(rate)}"     # no '@': text tokens are @@...@@
            out[key] = m
            body.append(f"{s}{label_suffix} & {f0(rate)} & {f0(m['achieved_rate'])} & {len(rs)} & "
                        f"{f1(m['lat_ms_p50'])} & {f1(m['lat_ms_p99'])} & {f0(m['throughput_msg_s'])} & "
                        f"{f0(m['queue_depth_max'])} & {f0(m['db_bytes_per_msg'])} & {f0(m['lost'])}")
    cap = ("MQTT/TLS end to end with durable persistence (Mosquitto, QoS 1; publisher, broker and verifier on "
           f"{HOST_PHRASE}; 2 s warm-up, 10 s measurement, medians over repetitions). Sent: rate the single publisher process "
           "reached (it signs every PBTI message twice). Queue: largest verifier input queue; lost: published but not "
           "committed when the run stopped. ")
    head = ("\\textbf{System} & \\textbf{Offered} & \\textbf{Sent} & \\textbf{Reps} & \\textbf{p50} & \\textbf{p99} & "
            "\\textbf{Committed} & \\textbf{Queue} & \\textbf{Stored} & \\textbf{Lost}\\\\\n"
            " & (msg/s) & (msg/s) & & (ms) & (ms) & (msg/s) & (msg) & (B/msg) & (msg)")
    return table("tab:S60", cap, "@{}lrrrrrrrrr@{}", head, body, wide=True), out


def fastcanon() -> tuple[str, dict]:
    """E11-11p (secondary; AMENDMENT_02 section 6)."""
    rs = rows("fastcanon.jsonl")
    eq = {r["system"]: r["identical"] for r in rs if r["mode"] == "equivalence"}
    if set(eq) != {"B2", "B3", "PBTI"} or not all(eq.values()):
        raise SystemExit(f"fastcanon: equivalence {eq}")
    closed = disk_only([r for r in rs if r["mode"] == "closed"], "fastcanon closed")
    comps = disk_only([r for r in rs if r["mode"] == "components"], "fastcanon components")
    body, out = [], {}
    for s in ("B2", "B3", "PBTI"):
        thr = {v: {r["rep"]: r["throughput_msg_s"] for r in closed if r["system"] == s and r["canonicalizer"] == v}
               for v in ("reference", "fast")}
        if min(len(thr["reference"]), len(thr["fast"])) < 5:
            raise SystemExit(f"fastcanon: too few repetitions for {s}")
        gain = [thr["fast"][k] / thr["reference"][k] for k in thr["reference"]]
        canon = {v: med([r["us_per_msg"].get("canonicalization", 0.0) for r in comps
                         if r["system"] == s and r["canonicalizer"] == v]) for v in ("reference", "fast")}
        o = {"reference_msg_s": med(list(thr["reference"].values())), "fast_msg_s": med(list(thr["fast"].values())),
             "gain_median": med(gain), "gain_min": min(gain), "gain_max": max(gain), "gain_pct": 100 * (med(gain) - 1),
             "canon_us_reference": canon["reference"], "canon_us_fast": canon["fast"]}
        out[s] = o
        body.append(f"{s} & {f0(o['reference_msg_s'])} & {f0(o['fast_msg_s'])} & {f2(o['gain_median'])} "
                    f"({f2(o['gain_min'])}--{f2(o['gain_max'])}) & {f1(o['canon_us_reference'])} & "
                    f"{f1(o['canon_us_fast'])}")
    cap = ("Optimization investigated but not part of the measured system: a byte-identical faster RFC~8785 "
           "canonicalizer, applied to every system (closed loop on disk, 5 paired repetitions; canonicalization time "
           "from 3 component repetitions). Dispositions and stored data are identical with both. ")
    head = ("\\textbf{System} & \\textbf{Reference} & \\textbf{Fast} & \\textbf{Ratio} & \\textbf{Canon.} & "
            "\\textbf{Canon.}\\\\\n & (msg/s) & (msg/s) & & ref. ($\\mu$s) & fast ($\\mu$s)")
    return table("tab:S64", cap, "@{}lrrrrr@{}", head, body), out


GC_ARMS = [("PBTI", "default"), ("PBTI", "off"), ("B2", "default"), ("B2", "off")]
SPIKE_P99_MS = 300                                   # the diagnostic's stall threshold (gc_diagnostic.py)


def stalls() -> tuple[str, dict]:
    """E11-11n diagnosis and, if the pre-set rule allowed it, E11-11o (collector-off sensitivity)."""
    d = json.loads((PERF / "gc_diagnostic.json").read_text(encoding="utf-8"))
    arm = {a["arm"]: a for a in d["arms"]}
    out = {"decision": d["decision"], "gc_threshold": d["gc_threshold"],
           "arms": {n: {"onsets": len(a["stall_onsets"]), "onsets_gc": len(a["onsets_attributed_to_gc"]),
                        "lat_p99_ms": a["lat_p99_ms"], "lat_max_ms": a["lat_max_ms"],
                        "gc_over_100ms": len(a["gc_over_100ms"]),
                        "gc_max_ms": max([g["max_ms"] for g in a["gc_by_generation"].values()], default=0),
                        "gc_total_s": sum(g["total_ms"] for g in a["gc_by_generation"].values()) / 1000,
                        "commit_attributed": len(a["onsets_attributed"]["commit"]),
                        "unreachable_after_run": a["unreachable_after_run"]} for n, a in arm.items()}}
    for n, a in arm.items():                     # how busy the verifier was, calm seconds against stall seconds
        groups = {"calm": [], "spike": []}
        for x in a["series"]:
            if x["s"] <= 30 or x["lat_p99_ms"] is None:
                continue
            kind = "calm" if x["lat_p99_ms"] < 100 else "spike" if x["lat_p99_ms"] > SPIKE_P99_MS else None
            b = [y for y in a["seconds_budget"] if x["s"] - 1.5 <= y["s_start"] < x["s"] - 0.5 and y["messages"]]
            if kind and b:
                groups[kind].append(((b[0]["ingest_ms"] + b[0]["commit_ms"]) / 1000, b[0]["ingest_ms"] / b[0]["messages"]))
        for kind, v in groups.items():
            out["arms"][n][f"{kind}_busy_fraction"] = med([g[0] for g in v]) if v else None
            out["arms"][n][f"{kind}_ingest_ms_per_msg"] = med([g[1] for g in v]) if v else None
            out["arms"][n][f"{kind}_busy_pct"] = 100 * med([g[0] for g in v]) if v else None
    if not d["decision"]["run_E11_11o"]:
        return "", out
    body = []
    for system, mode in GC_ARMS:
        (r,) = accepted(disk_only(rows(f"gcvar_{system}_{mode}.jsonl"), "gcvar"), "gcvar")
        o = {k: r[k] for k in ("achieved_msg_s", "lat_p50_ms", "lat_p99_ms", "lat_max_ms", "rss_final_mb",
                               "unreachable_after_run")}
        out[f"{system}_{mode}"] = o
        body.append(f"{system} & {mode} & {f0(o['achieved_msg_s'])} & {f1(o['lat_p50_ms'])} & {f0(o['lat_p99_ms'])} & "
                    f"{f0(o['lat_max_ms'])} & {f0(o['rss_final_mb'])}")
    cap = ("Sensitivity of sustained latency to CPython's cyclic garbage collector (not a deployment setting: with it "
           "off, the harness's queue polling leaves cycles uncollected). 1{,}000 msg/s for 300 s, seed 2, verifier "
           "process only; identical dispositions and stored data with and without it (equivalence check). ")
    head = ("\\textbf{System} & \\textbf{Collector} & \\textbf{Achieved} & \\textbf{p50} & \\textbf{p99} & "
            "\\textbf{Max} & \\textbf{RSS}\\\\\n & & (msg/s) & (ms) & (ms) & (ms) & (MB)")
    return table("tab:S65", cap, "@{}llrrrrr@{}", head, body), out


def canon_disturbance(runs: dict, out: dict) -> str:
    """Environment B: the Amendment 04 rule applied to every E11-11r run (on A this was stated from the host records)."""
    samples = host_samples()
    flags = {i: host_window(samples, PROVENANCE / f"canon_{i}_{r['system']}_{r['canon']}.provenance.json")["disturbed"]
             for i, r in runs.items()}
    out["disturbed_runs"] = [i for i in sorted(flags) if flags[i]]
    if not out["disturbed_runs"]:
        return "By the rule of Amendment 04 (Table~S66), no run was disturbed. "
    names = " and ".join(str(i) for i in out["disturbed_runs"])
    return f"By the rule of Amendment 04 (Table~S66), run{'s' if len(out['disturbed_runs']) > 1 else ''} {names} " \
           f"{'were' if len(out['disturbed_runs']) > 1 else 'was'} disturbed (reported, not excluded). "


def canon_sustained() -> tuple[str, dict]:
    """E11-11r (secondary; AMENDMENT_03): reference against fast canonicalizer in sustained load, and its prediction."""
    runs = {}
    for f in sorted(PERF.glob("canon_*.jsonl")):
        (r,) = accepted(disk_only(rows(f.name), f.name), f.name)
        _, order, system, canon = f.stem.split("_")
        s = [x for x in r["series"] if x["s"] > 30 and x["lat_p99_ms"] is not None]
        runs[int(order)] = {"system": system, "canon": canon, "lat_p50_ms": r["lat_p50_ms"],
                            "lat_p99_ms": r["lat_p99_ms"], "lat_max_ms": r["lat_max_ms"],
                            "seconds_over_300": sum(x["lat_p99_ms"] > 300 for x in s),
                            "cpu_pct_median": med([x["cpu_pct"] for x in s]), "achieved_msg_s": r["achieved_msg_s"]}
    if len(runs) != 6:
        raise SystemExit(f"E11-11r: {len(runs)} of 6 runs")
    pairs = [(runs[1], runs[2]), (runs[4], runs[3])]                       # PBTI: (reference, fast) twice
    for ref, fast in pairs:
        assert (ref["system"], ref["canon"], fast["canon"]) == ("PBTI", "reference", "fast")
    held = all(f["lat_p99_ms"] < r["lat_p99_ms"] and f["seconds_over_300"] < r["seconds_over_300"] for r, f in pairs)
    b2 = {runs[i]["canon"]: runs[i] for i in (5, 6)}
    b2_ratio = max(b2["fast"]["lat_p99_ms"], b2["reference"]["lat_p99_ms"]) / min(b2["fast"]["lat_p99_ms"],
                                                                                  b2["reference"]["lat_p99_ms"])
    out = {"runs": [dict(order=i, **runs[i]) for i in sorted(runs)], "pbti_prediction_held": held,
           "b2_p99_ratio": b2_ratio, "b2_prediction_held": b2_ratio < 2,
           "pbti_p99": {c: med([runs[i]["lat_p99_ms"] for i in (1, 2, 3, 4) if runs[i]["canon"] == c])
                        for c in ("reference", "fast")}}
    body = [f"{runs[i]['system']} & {runs[i]['canon']} & {f1(runs[i]['lat_p50_ms'])} & {f0(runs[i]['lat_p99_ms'])} & "
            f"{f0(runs[i]['lat_max_ms'])} & {f0(runs[i]['seconds_over_300'])} & {f0(runs[i]['cpu_pct_median'])}"
            for i in sorted(runs)]
    cap = ("Test of the queueing explanation of the latency tail (optimization investigation, secondary): 1{,}000 "
           "messages/s for 300 s, seed 2, in the order run, with the reference or the byte-identical fast "
           "canonicalizer in the verifier. Over 300: seconds (after the first 30) whose p99 exceeded 300 ms. " + (
               "Runs 3--6 followed an operating-system restart (Table~S10); the third, the fast run of the second PBTI "
               "pair, was disturbed by other load on the laptop. " if not LINUX_WORKER else canon_disturbance(runs, out)))
    head = ("\\textbf{System} & \\textbf{Canonicalizer} & \\textbf{p50} & \\textbf{p99} & \\textbf{Max} & "
            "\\textbf{Over 300} & \\textbf{CPU}\\\\\n & & (ms) & (ms) & (ms) & (s) & (\\%)")
    return table("tab:S65", cap, "@{}llrrrrr@{}", head, body), out


def host_samples() -> list:
    """Every host-monitor sample: (time, CPU %, processor speed %, pages input/s or None)."""
    out = []
    for f in sorted(HOST_MONITOR.glob("host_monitor*.csv")):
        with open(f, encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                pages = r.get("pages_input_per_s")
                speed = r.get("cpu_performance_pct")                # empty on B where cpufreq is not exposed
                out.append((dt.datetime.fromisoformat(r["time_utc"].replace("Z", "+00:00")), float(r["host_cpu_pct"]),
                            float(speed) if speed not in (None, "") else None,
                            float(pages) if pages not in (None, "") else None))
    return out


def host_window(samples: list, prov_file: Path) -> dict:
    d = json.loads(prov_file.read_text(encoding="utf-8"))
    if d["status"] != "success":
        raise SystemExit(f"{prov_file.name}: status {d['status']}")
    t0, t1 = (dt.datetime.strptime(d[k], "%Y-%m-%dT%H:%M:%S%z") for k in ("started", "ended"))
    w = [x for x in samples if t0 <= x[0] <= t1]
    if len(w) < 6:
        raise SystemExit(f"{prov_file.name}: only {len(w)} host samples")
    pages = sorted(x[3] for x in w if x[3] is not None)
    speeds = [x[2] for x in w if x[2] is not None]
    out = {"started": d["started"], "host_cpu_mean": statistics.mean(x[1] for x in w),
           "speed_mean": statistics.mean(speeds) if speeds else None,                  # None: not determinable (B)
           "pages_p95": pages[int(0.95 * (len(pages) - 1))] if pages else None}
    out["disturbed"] = (out["host_cpu_mean"] >= 30 or (out["speed_mean"] is not None and out["speed_mean"] < 145)
                        or (out["pages_p95"] is not None and out["pages_p95"] > 1000))       # AMENDMENT_04
    return out


def tail_row(system: str, series: list, rate: float, seconds: float, p50: float, p99: float, mx: float,
             achieved: float) -> dict:
    steady = [x for x in series if x["s"] > 30]
    backlog_slope = slope([x["s"] for x in steady], [x["backlog"] for x in steady])
    keeps_up = achieved >= 0.99 * rate and series[-1]["backlog"] < rate and backlog_slope < 0.01 * rate
    return {"system": system, "seconds": seconds, "lat_p50_ms": p50, "lat_p99_ms": p99, "lat_max_ms": mx,
            "seconds_over_300": sum(x["lat_p99_ms"] > 300 for x in steady if x["lat_p99_ms"] is not None),
            "keeps_up": keeps_up}


def spread() -> tuple[str, dict]:
    """E11-11s (AMENDMENT_04): every reference-configuration run at 1,000 msg/s, with host load and disturbance flags."""
    samples = host_samples()
    runs = []

    def from_file(study, seed, name, prov_file):
        (r,) = accepted(disk_only(rows(name), name), name)
        if r["rate"] != 1000 or r.get("canonicalizer") not in (None, "reference"):
            raise SystemExit(f"{name}: not a reference run at 1000 msg/s")
        o = tail_row(r["system"], r["series"], 1000, r["seconds"], r["lat_p50_ms"], r["lat_p99_ms"], r["lat_max_ms"],
                     r["achieved_msg_s"])
        o.update(study=study, seed=seed, **host_window(samples, prov_file))
        runs.append(o)

    from_file("E11-11d", 1, "sustained_PBTI_1000.jsonl", PROVENANCE / "sust_pbti1000.provenance.json")
    from_file("E11-11e", 1, "sustained_B2_1000.jsonl", PROVENANCE / "sust_b2_1000.provenance.json")
    diag = json.loads((PERF / "gc_diagnostic.json").read_text(encoding="utf-8"))
    (a,) = [x for x in diag["arms"] if x["arm"] == "default"]
    o = tail_row("PBTI", a["series"], 1000, a["seconds"], a["lat_p50_ms"], a["lat_p99_ms"], a["lat_max_ms"],
                 a["achieved_msg_s"])
    o.update(study="E11-11n$^{a}$", seed=a["seed"], **host_window(samples, PROVENANCE / "gc_diag.provenance.json"))
    runs.append(o)
    for n, sysname in (("canon_1_PBTI_reference", "PBTI"), ("canon_4_PBTI_reference", "PBTI"),
                       ("canon_6_B2_reference", "B2")):
        from_file("E11-11r", 2, f"{n}.jsonl", PROVENANCE / f"{n}.provenance.json")
    for f in sorted(PERF.glob("spread_*.jsonl")):
        _, sysname, rate, seed = f.stem.split("_")
        from_file("E11-11s", int(seed[4:]), f.name, SPREAD_PROVENANCE / f"{f.stem}.provenance.json")
    new = [r for r in runs if r["study"] == "E11-11s"]                  # AMENDMENT_04 planned six (deviation: three)
    if not {r["system"] for r in new} == {"PBTI", "B2"} or len(new) > 6:
        raise SystemExit(f"E11-11s: unexpected runs {[(r['system'], r['seed']) for r in new]}")
    runs.sort(key=lambda r: (r["system"] != "PBTI", r["started"]))
    out = {"runs": runs, "systems": {}, "planned_new_runs": 6, "completed_new_runs": len(new)}
    for sysname in ("PBTI", "B2"):
        xs = [r for r in runs if r["system"] == sysname]
        clean = [r for r in xs if not r["disturbed"]]
        out["systems"][sysname] = {
            "n": len(xs), "n_clean": len(clean), "keeps_up_all": all(r["keeps_up"] for r in xs),
            "p99_median": med([r["lat_p99_ms"] for r in xs]), "p99_min": min(r["lat_p99_ms"] for r in xs),
            "p99_max": max(r["lat_p99_ms"] for r in xs),
            "p99_median_clean": med([r["lat_p99_ms"] for r in clean]) if clean else None,
            "p99_min_clean": min((r["lat_p99_ms"] for r in clean), default=None),
            "p99_max_clean": max((r["lat_p99_ms"] for r in clean), default=None),
            "p50_min": min(r["lat_p50_ms"] for r in xs), "p50_max": max(r["lat_p50_ms"] for r in xs)}
    body = [f"{r['system']} & {r['study']} & {r['seed']} & {f0(r['seconds'])} & {f1(r['lat_p50_ms'])} & "
            f"{f0(r['lat_p99_ms'])} & {f0(r['seconds_over_300'])} & {'yes' if r['keeps_up'] else 'no'} & "
            f"{f0(r['host_cpu_mean'])} & {'--' if r['speed_mean'] is None else f0(r['speed_mean'])} & "
            f"{'--' if r['pages_p95'] is None else f0(r['pages_p95'])} & "
            f"{'yes' if r['disturbed'] else ('n.d.' if r['pages_p95'] is None else 'no')}"
            for r in runs]
    cap = ("Every run at 1{,}000 messages/s in the reference configuration, in time order per system (collector on, "
           f"reference canonicalizer; {HOST_PHRASE}). Over 300: seconds after the first 30 whose p99 exceeded 300 ms. "
           "Keeps up: criterion of Amendment 01. Host columns: mean processor load and speed during the run and the "
           "95th percentile of pages read back per second (--: not recorded). Disturbed (Amendment 04, reported, not "
           "excluded): host load at least 30\\%, speed below 145\\%"
           + (" (speed not determinable where the processor speed is not exposed: --)"
              if any(r["speed_mean"] is None for r in runs) else "")
           + ", or pages above 1{,}000/s (n.d.: not determinable, the "
           "pages criterion was not recorded). $^{a}$instrumented "
           "diagnostic run on a development seed; its host columns cover both arms of that diagnostic. "
           + (f"Of the six runs planned by Amendment 04, {len(new)} completed (Table~S10). "
              if len(new) < 6 or not LINUX_WORKER else "All six runs planned by Amendment 04 completed. "))
    head = ("\\textbf{System} & \\textbf{Study} & \\textbf{Seed} & \\textbf{Time} & \\textbf{p50} & \\textbf{p99} & "
            "\\textbf{Over 300} & \\textbf{Keeps} & \\textbf{Load} & \\textbf{Speed} & \\textbf{Pages} & "
            "\\textbf{Disturbed}\\\\\n & & & (s) & (ms) & (ms) & (s) & up & (\\%) & (\\%) & (p95/s) &")
    return table("tab:S66", cap, "@{}llrrrrrlrrrl@{}", head, body, wide=True), out


def paging() -> dict:
    """AMENDMENT_02 section 3: no run used may be paging-affected (guest swap or memory stall; host page-file rise)."""
    samples = []
    for f in sorted(HOST_MONITOR.glob("host_monitor_*.csv")):
        with open(f, encoding="utf-8-sig", newline="") as fh:
            samples += [(dt.datetime.fromisoformat(r["time_utc"].replace("Z", "+00:00")), float(r["pagefile_pct"]))
                        for r in csv.DictReader(fh) if r.get("pagefile_pct")]
    out = {"runs": 0, "guest_counters": 0, "host_counters": 0, "max_guest_swap_mb": 0, "host_pagefile_rise_max": 0.0,
           "not_successful": []}
    swaps = []                                     # B (Amendment 08 section 5): swap-outs per second must be 0
    if LINUX_WORKER:
        out.update(swap_counters=0, swap_out_max_per_s=0.0)
        for f in sorted(HOST_MONITOR.glob("host_monitor_*.csv")):
            with open(f, encoding="utf-8-sig", newline="") as fh:
                swaps += [(dt.datetime.fromisoformat(r["time_utc"].replace("Z", "+00:00")), float(r["pages_output_per_s"]))
                          for r in csv.DictReader(fh) if r.get("pages_output_per_s") not in (None, "")]
    bad = []
    for f in sorted(PROVENANCE.glob("*.provenance.json")) + sorted(SPREAD_PROVENANCE.glob("*.provenance.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        if d["status"] != "success":
            out["not_successful"].append(d["name"])
            continue
        out["runs"] += 1
        out["max_guest_swap_mb"] = max(out["max_guest_swap_mb"], d.get("max_swap_used_mb") or 0)
        gp = d.get("guest_paging")
        if gp is not None:
            out["guest_counters"] += 1
            if gp["flagged"]:
                bad.append((d["name"], "guest"))
        t0, t1 = (dt.datetime.strptime(d[k], "%Y-%m-%dT%H:%M:%S%z") for k in ("started", "ended"))
        window = [p for t, p in samples if t0 <= t <= t1]
        if window:
            out["host_counters"] += 1
            rise = max(window) - window[0]
            out["host_pagefile_rise_max"] = round(max(out["host_pagefile_rise_max"], rise), 2)
            if rise > 10:
                bad.append((d["name"], "host page file"))
        sw = [v for t, v in swaps if t0 <= t <= t1]
        if sw:
            out["swap_counters"] += 1
            out["swap_out_max_per_s"] = max(out["swap_out_max_per_s"], max(sw))
            if max(sw) > 0:
                bad.append((d["name"], "swap activity"))
    if bad or out["max_guest_swap_mb"] > 0:
        raise SystemExit(f"paging-affected runs: {bad} (guest swap {out['max_guest_swap_mb']} MB): exclude and rerun")
    return out


def sync_calls() -> dict:
    out = {}
    for line in SYNC.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r["system"] == "positive-control":
            if (r["fsync"], r["fdatasync"]) != (3, 3):
                raise SystemExit("sync count: positive control wrong")
            continue
        out[r["system"]] = r["fsync"] + r["fdatasync"]
    if set(out) != set(SYSTEMS):
        raise SystemExit(f"sync count: systems {sorted(out)}")
    return out


def main():
    out = configure(sys.argv[1:])
    out.mkdir(parents=True, exist_ok=True)
    closed, ab = closed_summary()
    tab_c, comp = components_table(closed)
    sync = sync_calls()
    tab_s, sus = sustained()
    tab_st, st = storage()
    tab_def, defs = storage_definitions(closed)
    tab_p, pay = payload()
    tab_m, mq = mqtt()
    tab_fc, fc = fastcanon() if (PERF / "fastcanon.jsonl").exists() else ("", None)          # E11-11p, Round 4
    tab_gc, gcd = stalls() if (PERF / "gc_diagnostic.json").exists() else ("", None)         # E11-11n/o, Round 4
    tab_cs, cs = canon_sustained() if list(PERF.glob("canon_*.jsonl")) else ("", None)        # E11-11r, Round 4
    tab_sp, sp = spread() if list(PERF.glob("spread_*.jsonl")) else ("", None)                  # E11-11s, Round 6
    for name, tex in (("tab_components", tab_c), ("tabS58_sustained", tab_s), ("tabS59_storage", tab_st),
                      ("tabS60_mqtt", tab_m), ("tabS61_ramdisk", ab_table(closed, ab, comp, sync)),
                      ("tabS62_storage_definitions", tab_def), ("tabS63_payload", tab_p),
                      ("tabS64_canonicalizer", tab_fc), ("tabS65_collector", tab_gc),
                      ("tabS65_canon_sustained", tab_cs), ("tabS66_spread", tab_sp)):
        if not tex:                               # not measured yet, or E11-11o not run (its decision rule)
            continue
        (out / f"{name}.tex").write_text("% generated by analysis/v11/make_perf_tables.py -- do not edit\n" + tex,
                                         encoding="utf-8", newline="\n")
    b2, pb, bl = closed["B2"], closed["PBTI"], closed["PBTI-blobs"]
    summary = {"host": header("closed.jsonl")["host"], "env": header("closed.jsonl")["env"], "closed": closed,
               "ab": ab, "sync_calls": sync,
               "ratio_throughput_pbti_b2": pb["throughput_msg_s"] / b2["throughput_msg_s"],
               "ratio_throughput_pbti_b2_ram": ab["PBTI"]["ram_throughput_msg_s"] / ab["B2"]["ram_throughput_msg_s"],
               "ratio_bytes_pbti_b2": pb["db_bytes_per_msg"] / b2["db_bytes_per_msg"],
               "ratio_bytes_blobs_b2": bl["db_bytes_per_msg"] / b2["db_bytes_per_msg"],
               "ratio_bytes_pbti_b3": pb["db_bytes_per_msg"] / closed["B3"]["db_bytes_per_msg"],
               "ratio_wire_pbti_b2": pb["wire_bytes"] / b2["wire_bytes"],
               "durable_evidence_throughput_cost_pct": 100 * (1 - pb["throughput_msg_s"] / bl["throughput_msg_s"]),
               "sigver_share_pct": 100 * comp["components"]["PBTI"]["signature verification"] / comp["total_us"]["PBTI"],
               "half_capacity_msg_s": pb["throughput_msg_s"] / 2,
               "overload_pct_of_closed": 100 * sus["PBTI_over"]["offered_phase_msg_s"] / pb["throughput_msg_s"],
               **comp, "sustained": sus, "storage": st, "storage_definitions": defs, "payload": pay, "mqtt": mq,
               "fastcanon": fc, "stalls": gcd, "canon_sustained": cs, "spread": sp, "paging": paging()}
    if LINUX_WORKER:                                  # environment B (Amendment 08); A's summary keeps its keys
        def rel(p: Path) -> str:                     # never a local absolute path (it would name the authors' machine)
            p = Path(p).resolve()
            for base, tag in ((ROOT, ""), (ROOT.parents[1], "<workspace>/")):
                try:
                    return tag + p.relative_to(base.resolve()).as_posix()
                except ValueError:
                    pass
            return p.name
        summary["environment"] = {"name": "B", "host_phrase": HOST_PHRASE, "perf": rel(PERF), "host": rel(HOST_MONITOR.parent),
                                  "sync": rel(SYNC)}
    (PERF / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k.startswith("ratio") or k.startswith("durable")}, indent=1))
    print(json.dumps(sus, indent=1))


if __name__ == "__main__":
    main()
