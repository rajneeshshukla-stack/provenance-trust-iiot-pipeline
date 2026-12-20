#!/usr/bin/env python3
"""V11 campaign runner.  A JSON config lists scenario/arm designs and seeds; each run writes one JSON line.

usage: python3 experiments/v11/run_v11.py CONFIG.json --out results/v11/raw/X.jsonl [--workers N] [--seeds-n K]
       [--fastcanon]
Resumable: specifications already present (without error) in --out are skipped.  A manifest with the config, its
SHA-256, the source digest, git commit, environment and options is written next to the output.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing as mp
import platform
import subprocess
import sys
import time
import traceback
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "experiments"))
sys.path.insert(0, str(ROOT / "experiments" / "v11"))

import run_campaign as rc                       # noqa: E402  (source digest)
from pbti.oracle import evaluate                # noqa: E402
from pbti.temporal import temporal_metrics      # noqa: E402
from pbti.audit import audit_pbti               # noqa: E402
from pbti.v11.arms import ARMS, build_arm       # noqa: E402
from pbti.v11.metrics import horizon_metrics, legit_population  # noqa: E402
import workloads                                # noqa: E402  (registers V11 scenarios)

KEYS = ("campaign", "scenario", "arm", "seed", "variant")


def multi_outcomes(w) -> dict:
    legit, reach = Counter(), Counter()
    for tr in w.truth:
        legit[tr["ck"]] += 1
        if tr["o"].meta.get("gw_accepted"):
            reach[tr["ck"]] += 1
    auth = Counter(ck for _, ck in w.sys.authoritative())
    counts = w.sys.disposition_counts()
    return {"system": w.cfg.system, "seed": w.cfg.seed, "n_reachable": sum(reach.values()),
            "legit_missing": sum(reach[c] - min(auth[c], reach[c]) for c in reach),
            "nonlegit_auth": sum(n for c, n in auth.items() if c not in legit),
            "dup_auth": sum(max(0, auth[c] - legit[c]) for c in auth if c in legit),
            "conflicts": sum(n for k, n in counts.items() if k.startswith("CONFLICT")),
            "per_instance": w.sys.per_instance, "dispositions": counts}


def job(spec: dict) -> dict:
    t0 = time.perf_counter()
    try:
        kw = dict(spec.get("cfg", {}))
        w, pair = build_arm(spec["scenario"], ARMS[spec["arm"]], spec["seed"], temporal=True,
                            policy_params=spec.get("policy_params"), drain_ms=spec["drain_ms"], **kw)
        workloads.instrument(spec["scenario"], w)
        w.run()
        is_multi = ARMS[spec["arm"]]["kind"] == "multi"
        r = multi_outcomes(w) if is_multi else evaluate(w)
        if not pair:
            r.update(temporal_metrics(w))
        legit = legit_population(w, pair_keys=pair)
        d = w.cfg.duration_ms
        for h in spec["horizons_s"]:
            r.update({f"h{h}_{k}": v for k, v in horizon_metrics(w.tracer.log, legit, d + h * 1000).items()})
        end = horizon_metrics(w.tracer.log, legit, d + w.cfg.drain_ms)
        r.update({f"end_{k}": v for k, v in end.items()})
        if pair:                                  # registered column names for the pair-level systems
            r.update(tm_reach=end["n"], tm_wh_rec_s=end["W"] * end["n"], tm_nl_rec_s=end["NLX"],
                     tm_avail_5s=end["AV5"], tm_end_state_matches_authoritative=(
                         w.tracer.end_state() == {((k, ck), ck) for k, ck in w.sys.authoritative()}))
        r.update({k: spec[k] for k in KEYS})
        r["cfg"], r["policy_params"], r["drain_ms"] = spec.get("cfg", {}), spec.get("policy_params"), spec["drain_ms"]
        if w.reviewer is not None:
            r.update(review_decisions=w.reviewer.decisions, review_deferrals=getattr(w.reviewer, "deferrals", 0),
                     review_mode=w.cfg.review_mode, review_rule=w.reviewer.rule)
        if hasattr(w.sys, "v9_counters"):
            r.update(w.sys.v9_counters())
        for k in ("sh_holds", "sh_released", "sh_timeouts"):
            if hasattr(w.sys, k):
                r[k] = getattr(w.sys, k)
        if hasattr(w.sys, "conflicted"):
            r["bp_conflicted_identities"] = len(w.sys.conflicted)
        workloads.extra_results(spec["scenario"], w, r)
        if spec.get("audit") and ARMS[spec["arm"]]["kind"] in ("pbti", "feed", "sh", "hardened"):
            a = audit_pbti(w.sys, replay=True)
            r.update(audit_pass=a["pass"], audit_findings=a["findings"])
        r["wall_s"] = time.perf_counter() - t0
        return r
    except Exception as e:  # noqa: BLE001  (recorded, never a result)
        return {"error": repr(e), "trace": traceback.format_exc(), **{k: spec.get(k) for k in KEYS}}


def expand(conf: dict, seeds_n: int | None = None) -> list[dict]:
    start, n = conf["seeds"]["start"], seeds_n or conf["seeds"]["n"]
    out = []
    for d in conf["design"]:
        for sc in d["scenarios"]:
            for arm_name in d["arms"]:
                for var in d.get("variants", [{"variant": "-"}]):
                    for i, seed in enumerate(range(start, start + n)):
                        out.append({"campaign": conf["campaign"], "scenario": sc, "arm": arm_name, "seed": seed,
                                    "variant": var["variant"], "cfg": var.get("cfg", d.get("cfg", {})),
                                    "policy_params": var.get("policy_params", conf.get("policy_params")),
                                    "drain_ms": d.get("drain_ms", conf.get("drain_ms", 180_000)),
                                    "horizons_s": conf.get("horizons_s", [10, 30, 60, 120, 180]),
                                    "audit": i < conf.get("audit_seeds", 0)})
    return out


def key_of(r):
    return tuple(json.dumps(r.get(k)) for k in KEYS)


def manifest(conf_path: Path, conf: dict, a, n: int) -> dict:
    def git(*args):
        return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True).stdout.strip()
    import cryptography
    return {"campaign": conf["campaign"], "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "command": " ".join(sys.argv), "config_file": str(conf_path),
            "config_sha256": hashlib.sha256(conf_path.read_bytes()).hexdigest(), "config": conf, "n_specs": n,
            "source_sha256": rc.source_digest(), "git_commit": git("rev-parse", "HEAD"),
            "git_dirty_src": bool(git("status", "--porcelain", "--", "src", "experiments")),
            "python": sys.version, "platform": platform.platform(), "cryptography": cryptography.__version__,
            "fastcanon": a.fastcanon, "workers": a.workers}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--seeds-n", type=int, default=None, help="override the number of seeds (pilots only)")
    ap.add_argument("--fastcanon", action="store_true")
    a = ap.parse_args()
    cpath = Path(a.config)
    conf = json.loads(cpath.read_text())
    if a.fastcanon:
        from pbti.v11 import fastcanon
        fastcanon.install()
    todo = expand(conf, a.seeds_n)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if out.exists():
        for line in out.read_text().splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if "error" not in row:
                done.add(key_of(row))
    todo = [s for s in todo if key_of(s) not in done]
    mpath = out.with_suffix(".manifest.json")
    man = manifest(cpath, conf, a, len(todo))
    if mpath.exists():
        old = json.loads(mpath.read_text())
        old.setdefault("resumed", []).append(man)
        man = old
    mpath.write_text(json.dumps(man, indent=1, default=str))
    print(f"[{conf['campaign']}] {len(done)} present, {len(todo)} to run", flush=True)
    t0, n, errors = time.time(), 0, 0
    with open(out, "a") as fh, mp.get_context("fork").Pool(a.workers, maxtasksperchild=16) as pool:
        for r in pool.imap_unordered(job, todo):
            fh.write(json.dumps(r, default=str) + "\n")
            fh.flush()
            n += 1
            errors += "error" in r
            if "error" in r and errors <= 3:
                print(r["trace"], flush=True)
            if n % 50 == 0 or n == len(todo):
                print(f"[{conf['campaign']}] {n}/{len(todo)} errors={errors} {time.time() - t0:.0f}s", flush=True)
    print("written", out, "errors", errors)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
