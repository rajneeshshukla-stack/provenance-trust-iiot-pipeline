#!/usr/bin/env python3
"""V11 analysis, frozen before the confirmatory runs (research/V11/PROTOCOL_V11.md).

Paired differences by seed; percentile bootstrap of the mean (10,000 resamples, seeded per comparison), two-sided
Wilcoxon signed-rank, Holm correction within each family (campaign x outcome) and the registered mechanical
classification and margins, all imported from the registered analysis (analysis/analyze_v4.py).  Predictions are
checked mechanically.  Added for R2-13 (margin sensitivity) and R2-14 (rare events, discreteness, tails).

usage: python3 analysis/v11/analyze_v11.py RAW_DIR OUT_DIR
"""
from __future__ import annotations

import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy import stats

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "analysis"))
import analyze_v4 as R  # noqa: E402  (registered statistics)

OUT_CODES = ("O1", "O2", "NLX", "W", "AV5")
MULTIPLIERS = (0.25, 0.5, 1.0, 2.0, 4.0)
REVIEW4 = ("S05_stolen_key", "S08_seq_reuse_bug", "S12_beyond_horizon", "S99_mixed")
SHORT = {"identical": "id", "equivalent within margin": "eq",
         "equivalent within margin (significant difference)": "eq*", "better beyond margin": "BETTER",
         "worse beyond margin": "WORSE", "different, within margin": "diff<m", "inconclusive": "incon"}
SAME = {"identical", "equivalent within margin", "equivalent within margin (significant difference)"}


def load(raw: Path, campaign: str):
    p = raw / f"{campaign}.jsonl"
    if not p.exists():
        return []
    rows, latest = [], {}
    for line in p.read_text().splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if "error" in r:
            continue
        latest[(r["scenario"], r["arm"], r["seed"], r["variant"])] = r
    rows = list(latest.values())
    return rows


def index(rows, variant_in_arm=False):
    by = defaultdict(lambda: defaultdict(dict))
    for r in rows:
        arm = f"{r['arm']}@{r['variant']}" if variant_in_arm else r["arm"]
        by[r["scenario"]][arm][r["seed"]] = r
    return by


def outcome(code, r, prefix=""):
    if not prefix:
        return R.OUTCOMES[code][0](r)
    return r[f"{prefix}_{code}"]


def compare(by, comps, code, campaign, prefix="", margin_mult=1.0):
    pref = R.OUTCOMES[code][1]
    res = []
    for cell, a_arm, b_arm in comps:
        a, b = by.get(cell, {}).get(a_arm, {}), by.get(cell, {}).get(b_arm, {})
        seeds = sorted(set(a) & set(b))
        if len(seeds) < 2:
            continue
        d = [outcome(code, a[s], prefix) - outcome(code, b[s], prefix) for s in seeds]
        key = f"V11|{campaign}|{code}|{prefix}|{cell}|{a_arm}|{b_arm}"
        ci = R.boot(d, key=key)
        res.append({"campaign": campaign, "horizon": prefix, "outcome": code, "cell": cell, "arm": a_arm, "ref": b_arm,
                    "n": len(seeds), "d": d, "mean_d": float(np.mean(d)),
                    "mean_arm": float(np.mean([outcome(code, a[s], prefix) for s in seeds])),
                    "mean_ref": float(np.mean([outcome(code, b[s], prefix) for s in seeds])),
                    "ci95": ci[95], "ci90": ci[90], "p": R.wilcoxon(d), "direction": pref,
                    "margin": margin_mult * R.margin(code, [b[s] for s in seeds]),
                    "distinct_d": len(set(d)), "zero_frac": float(np.mean([x == 0 for x in d])),
                    "min_d": float(min(d)), "max_d": float(max(d))})
    if res:
        for r, pa in zip(res, R.holm([r["p"] for r in res])):
            r["p_holm"] = float(pa)
            r["m_family"] = len(res)
            r["class"] = R.classify(r)
    return res


def signflip_p(d, n=100_000, seed=1):
    """Monte-Carlo sign-flip (paired permutation) p-value of the mean, a distribution-free check for discrete data."""
    d = np.asarray(d, float)
    if np.all(d == 0):
        return 1.0
    rng = np.random.default_rng(seed)
    obs = abs(d.mean())
    signs = rng.choice([-1.0, 1.0], size=(n, len(d)))
    return float((np.abs((signs * d).mean(axis=1)) >= obs - 1e-12).mean())


def clopper_pearson(k, n, level=0.95):
    a = (1 - level) / 2
    lo = 0.0 if k == 0 else float(stats.beta.ppf(a, k, n - k + 1))
    hi = 1.0 if k == n else float(stats.beta.ppf(1 - a, k + 1, n - k))
    return lo, hi


def write_csv(path: Path, recs: list, drop=("d",)):
    if not recs:
        return
    cols = [c for c in recs[0] if c not in drop]
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in recs:
            w.writerow(r)


def cell_means(rows):
    by = defaultdict(list)
    for r in rows:
        by[(r["scenario"], r["arm"], r["variant"])].append(r)
    out = []
    for (sc, arm, var), rs in sorted(by.items()):
        m = {c: float(np.mean([R.OUTCOMES[c][0](r) for r in rs])) for c in OUT_CODES}
        extra = {}
        for k in ("end_AV5S", "end_W_delay", "end_W_interrupted", "end_W_lost_after", "end_W_never", "end_WD_transient",
                  "end_WD_final", "end_NL_max_s", "end_NL_p95_s", "end_NL_pairs_ever", "readmit_refused_n",
                  "rev_precomp_recovered", "rev_forged_emitted", "review_decisions", "held_distinct_ever",
                  "dup_auth", "conflicts"):
            v = [r[k] for r in rs if isinstance(r.get(k), (int, float))]
            if v:
                extra[k] = float(np.mean(v))
        k1 = sum(r["nonlegit_auth"] > 0 for r in rs)
        lo, hi = clopper_pearson(k1, len(rs))
        out.append({"scenario": sc, "arm": arm, "variant": var, "n": len(rs), **m,
                    "runs_with_forged_retained": k1, "p_forged_run_lo95": lo, "p_forged_run_hi95": hi,
                    "max_forged_retained": max(r["nonlegit_auth"] for r in rs),
                    "audits": sum("audit_pass" in r for r in rs),
                    "audits_passed": sum(bool(r.get("audit_pass")) for r in rs),
                    "tracer_matches": sum(bool(r.get("tm_end_state_matches_authoritative", True)) for r in rs),
                    **extra})
    keys = sorted({k for o in out for k in o})
    for o in out:
        for k in keys:
            o.setdefault(k, "")
    return out


# ------------------------------------------------------------------ prespecified comparison sets and predictions
def comps_e1101(cells):
    pairs = [("B5-60/10", "PBTI"), ("B5-ev", "PBTI"), ("B5-60/10", "PBTI-R-60/10"), ("B5-ev", "PBTI-R-ev"),
             ("B5-RA-60/10", "B5-60/10"), ("B5-RT0-60/10", "B5-60/10"), ("B5-RA-ev", "B5-ev"),
             ("B5-RA-60/10", "PBTI-R-60/10"), ("B5-RA-ev", "PBTI-R-ev"), ("B5-FC-60/10", "B5-60/10"),
             ("B5-W60-60/10", "B5-60/10"), ("B5-RA-FC-60/10", "B5-RA-60/10"), ("BP", "PBTI"), ("B5s", "B5-60/10")]
    return [(c, a, b) for c in cells for a, b in pairs]


def comps_e1101r(cells):
    return [(c, a, b) for c in cells for a, b in
            [("B5-60/10", "PBTI"), ("B5-ev", "PBTI"), ("B5-60/10", "PBTI-R-60/10"), ("B5s", "PBTI")]]


def comps_e1102(cells):
    return [(c, a, b) for c in cells for a, b in
            [("B5-60/10", "PBTI"), ("B5-ev", "PBTI"), ("B5-60/10", "PBTI-R-60/10"), ("B5-RA-60/10", "B5-60/10"),
             ("B5-FC-60/10", "B5-60/10"), ("B5-W60-60/10", "B5-60/10"), ("BP", "PBTI")]]


# (campaign, outcome, arm, ref, cells, allowed classes) -- evaluated mechanically
PREDICTIONS = [
    ("P1a", "E11-01", "O1", "B5-60/10", "PBTI", REVIEW4, SAME),
    ("P1b", "E11-01", "W", "B5-60/10", "PBTI", ("S05_stolen_key", "S08_seq_reuse_bug", "S99_mixed"),
     {"worse beyond margin"}),
    ("P1c", "E11-01", "NLX", "B5-60/10", "PBTI", ("S99_mixed",), {"better beyond margin"}),
    ("P2a", "E11-01", "O1", "B5-60/10", "PBTI-R-60/10", REVIEW4, SAME),
    ("P2b", "E11-01", "O2", "B5-60/10", "PBTI-R-60/10", REVIEW4, SAME),
    ("P2c", "E11-01", "W", "B5-60/10", "PBTI-R-60/10", ("S05_stolen_key", "S08_seq_reuse_bug", "S99_mixed"),
     {"worse beyond margin"}),
    ("P2d", "E11-01", "W", "B5-ev", "PBTI-R-ev", REVIEW4, SAME),
    ("P2e", "E11-01", "NLX", "B5-ev", "PBTI-R-ev", REVIEW4, SAME),
    ("P3a", "E11-01", "O1", "B5-RA-60/10", "B5-60/10", REVIEW4, SAME),
    ("P3b", "E11-01", "NLX", "B5-RA-60/10", "B5-60/10", REVIEW4, SAME),
    ("P3c", "E11-01", "O2", "B5-RA-60/10", "B5-60/10", ("S05_stolen_key", "S08_seq_reuse_bug", "S12_beyond_horizon"),
     {"identical"}),
    ("P3d", "E11-01", "O2", "B5-RA-60/10", "B5-60/10", ("S99_mixed",),
     SAME | {"different, within margin"}),
    ("P4a", "E11-01", "W", "B5-RA-60/10", "PBTI-R-60/10", ("S05_stolen_key", "S08_seq_reuse_bug", "S99_mixed"),
     {"worse beyond margin"}),
    ("P5a", "E11-01", "O1", "B5-FC-60/10", "B5-60/10", REVIEW4, SAME),
    ("P5b", "E11-01", "W", "B5-FC-60/10", "B5-60/10", ("S99_mixed",),
     {"better beyond margin", "different, within margin", "equivalent within margin (significant difference)"}),
    ("P6a", "E11-01", "O1", "BP", "PBTI", ("S05_stolen_key", "S99_mixed"), {"worse beyond margin"}),
    ("P6b", "E11-01", "NLX", "BP", "PBTI", ("S05_stolen_key", "S99_mixed"), {"worse beyond margin"}),
    ("P7a", "E11-02", "W", "B5-FC-60/10", "B5-60/10", ("V11_W_onefork",), {"better beyond margin"}),
    ("P7b", "E11-02", "W", "B5-W60-60/10", "B5-60/10", ("V11_W_onefork",), {"better beyond margin"}),
    ("P7c", "E11-02", "W", "B5-60/10", "PBTI",
     ("V11_W_hetero", "V11_W_bursty", "V11_W_outage", "V11_W_multifork", "V11_W_onefork"), {"worse beyond margin"}),
    ("R1a", "E11-05", "O1", "PBTI-R-60/10@witness-local", "PBTI-R-60/10@none", ("V11_REV_exploit",), {"identical"}),
    ("R1b", "E11-05", "O1", "PBTI-R-60/10@discretionary", "PBTI-R-60/10@none", ("V11_REV_exploit",),
     {"worse beyond margin"}),
    ("R1c", "E11-05", "O1", "B5-60/10@discretionary", "B5-60/10@none", ("V11_REV_exploit",),
     {"worse beyond margin"}),
    ("R2a", "E11-05", "O2", "PBTI-R-60/10@witness-uplink", "PBTI-R-60/10@none", ("V11_REV_benign",), {"identical"}),
    ("R2b", "E11-05", "O2", "PBTI-R-60/10@witness-local", "PBTI-R-60/10@discretionary", ("V11_REV_benign",),
     SAME | {"different, within margin"}),
    ("R3a", "E11-05", "O1", "PBTI-R-60/10@witness-local", "PBTI-R-60/10@none", ("V11_REV_understated",),
     {"worse beyond margin"}),
    ("M1", "E11-10", "O1", "MV-part4", "PBTI", ("S05_stolen_key", "S06_replay", "S11_disconnect_recover", "S99_mixed"),
     {"identical"}),
    ("M2", "E11-10", "O1", "MV-rr4", "PBTI", ("S05_stolen_key",), {"worse beyond margin"}),
]


def main():
    raw, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    report = {"campaigns": {}, "predictions": [], "margin_sensitivity": [], "degenerate_checks": []}
    all_comps = {}
    for camp in ("E11-01", "E11-01R", "E11-02", "E11-05", "E11-09", "E11-10"):
        rows = load(raw, camp)
        if not rows:
            continue
        variant = camp == "E11-05"
        by = index(rows, variant)
        cells = sorted(by)
        if camp == "E11-01":
            comps = comps_e1101([c for c in REVIEW4 if c in by])
        elif camp == "E11-01R":
            comps = comps_e1101r(cells)
        elif camp == "E11-02":
            comps = comps_e1102(cells)
        elif camp == "E11-05":
            comps = []
            for c in cells:
                for a in ("PBTI-R-60/10", "B5-60/10"):
                    comps += [(c, f"{a}@discretionary", f"{a}@none"), (c, f"{a}@witness-local", f"{a}@none"),
                              (c, f"{a}@witness-local", f"{a}@discretionary"),
                              (c, f"{a}@witness-uplink", f"{a}@none")]
        elif camp == "E11-09":
            comps = [(c, "PBTI-H", "PBTI") for c in cells]
        else:
            comps = [(c, a, "PBTI") for c in cells for a in ("MV-part4", "MV-rr4", "MV-rand4")]
        res = []
        for code in OUT_CODES:
            if camp == "E11-10" and code in ("NLX", "W", "AV5"):
                for r_ in rows:
                    r_.setdefault("tm_nl_rec_s", r_.get("end_NLX"))
            res += compare(by, comps, code, camp)
        all_comps[camp] = res
        write_csv(out / f"{camp}_comparisons.csv", [{**r, "class_short": SHORT[r["class"]]} for r in res])
        write_csv(out / f"{camp}_cells.csv", cell_means(rows))
        report["campaigns"][camp] = {"runs": len(rows), "comparisons": len(res),
                                     "audits": sum("audit_pass" in r for r in rows),
                                     "audits_failed": sum(r.get("audit_pass") is False for r in rows)}
        for r in res:
            if r["distinct_d"] <= 3 and any(x != 0 for x in r["d"]):
                report["degenerate_checks"].append(
                    {k: r[k] for k in ("campaign", "outcome", "cell", "arm", "ref", "mean_d", "ci95", "distinct_d",
                                       "min_d", "max_d", "class")} | {"signflip_p": signflip_p(r["d"])})
        if camp in ("E11-01", "E11-02"):
            for m in MULTIPLIERS:
                counts = defaultdict(int)
                for code in OUT_CODES:
                    for r in compare(by, comps, code, camp, margin_mult=m):
                        counts[SHORT[r["class"]]] += 1
                report["margin_sensitivity"].append({"campaign": camp, "multiplier": m, **counts})

    for pid, camp, code, arm, ref, cells, allowed in PREDICTIONS:
        res = all_comps.get(camp)
        if res is None:
            continue
        found = {r["cell"]: r["class"] for r in res if r["outcome"] == code and r["arm"] == arm and r["ref"] == ref}
        obs = {c: found.get(c) for c in cells}
        report["predictions"].append({"id": pid, "campaign": camp, "outcome": code, "arm": arm, "ref": ref,
                                      "allowed": sorted(allowed), "observed": obs,
                                      "held": all(v in allowed for v in obs.values()) if all(obs.values()) else None})

    rows = load(raw, "E11-03")
    if rows:
        by = index(rows)
        horizons = sorted({int(k.split("_")[0][1:]) for k in rows[0] if k.startswith("h") and k.endswith("_W")})
        res = []
        for h in horizons:
            comps = [(c, a, b) for c in sorted(by) for a, b in
                     [("B5-60/10", "PBTI"), ("B5-60/10", "PBTI-R-60/10")]]
            for code in OUT_CODES:
                res += compare(by, comps, code, "E11-03", prefix=f"h{h}")
        write_csv(out / "E11-03_horizons.csv", [{**r, "class_short": SHORT[r["class"]]} for r in res])
        hm = []
        for (sc, arm), rs in sorted(((k, list(v.values())) for k, v in
                                     {(c, a): by[c][a] for c in by for a in by[c]}.items())):
            for h in horizons:
                hm.append({"scenario": sc, "arm": arm, "horizon_s": h, "n": len(rs),
                           **{k: float(np.mean([r[f"h{h}_{k}"] for r in rs])) for k in
                              ("W", "W_delay", "W_interrupted", "W_lost_after", "W_never", "NLX", "O1", "O2", "AV5",
                               "AV5S")}})
        write_csv(out / "E11-03_cells.csv", hm)
        report["campaigns"]["E11-03"] = {"runs": len(rows), "horizons_s": horizons}

    rows = load(raw, "E11-08")
    if rows:
        write_csv(out / "E11-08_cells.csv", cell_means(rows))
        report["campaigns"]["E11-08"] = {"runs": len(rows)}

    (out / "v11_analysis_report.json").write_text(json.dumps(report, indent=1, default=float))
    held = [p for p in report["predictions"] if p["held"] is True]
    failed = [p for p in report["predictions"] if p["held"] is False]
    print("campaigns:", json.dumps(report["campaigns"]))
    print(f"predictions held {len(held)}, failed {len(failed)}")
    for p in failed:
        print("  FAILED", p["id"], p["outcome"], p["arm"], "vs", p["ref"], p["observed"])


if __name__ == "__main__":
    main()
