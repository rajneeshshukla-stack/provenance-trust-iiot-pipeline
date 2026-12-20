#!/usr/bin/env python3
"""LaTeX tables and derived values for the V11 campaigns, generated from result files (never typed by hand).

Every claim of identity between configurations that a caption makes is checked here and raises if false.

usage: python3 analysis/v11/make_main_tables.py TABLE_OUT_DIR [--complexity FILE] [--host-phrase TEXT]
       (--complexity: the E11-07 result to tabulate, e.g. an Amendment 08 EC2 tree; --host-phrase: the host named in the
        caption of Table S48, default "one laptop")
reads  results/v11/summary/*.csv, results/v11/summary/v11_analysis_report.json, results/v11/raw/*.jsonl,
       results/v11/exploratory/margin_classes.csv
writes TABLE_OUT_DIR/*.tex and results/v11/exploratory/derived.json
"""
from __future__ import annotations

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "results" / "v11"
SUM = RES / "summary"

ARM = {
    "PBTI": "PBTI", "PBTI-R-60/10": "PBTI-R$_{60/10}$", "PBTI-R-ev": "PBTI-R$_{\\mathrm{ev}}$",
    "B5-60/10": "B5$_{60/10}$", "B5-ev": "B5$_{\\mathrm{ev}}$", "B5-RA-60/10": "B5-RA$_{60/10}$",
    "B5-RA-ev": "B5-RA$_{\\mathrm{ev}}$", "B5-RT0-60/10": "B5-RT0$_{60/10}$", "B5-FC-60/10": "B5-FC$_{60/10}$",
    "B5-W60-60/10": "B5-W60$_{60/10}$", "B5-RA-FC-60/10": "B5-RA-FC$_{60/10}$", "B5s": "B5s", "BP": "BP",
    "PBTI-SH": "PBTI-SH", "PBTI-H": "PBTI-H", "MV-part4": "MV-part4", "MV-rr4": "MV-rr4", "MV-rand4": "MV-rand4",
}
WL = {
    "S01_normal": "E1 no faults", "S02_payload_tamper": "E2 payload tamper", "S03_metadata_tamper": "E3 metadata tamper",
    "S04_unauthorized": "E4 unauthorized", "S05_stolen_key": "E5 stolen keys", "S06_replay": "E6 replays",
    "S07_duplicates": "E7 duplicates", "S08_seq_reuse_bug": "E8 sequence reuse", "S09_reorder": "E9 reordering",
    "S10_delay_clock": "E10 delay, clock faults", "S11_disconnect_recover": "E11/E12 partition",
    "S12_beyond_horizon": "E11b beyond horizon", "S13_rotation": "E13 rotation", "S14_revocation": "E14 revocation",
    "S15_edge_compromise": "E15 compromised gateway", "S99_mixed": "Mixed",
    "V11_W_hetero": "Heterogeneous rates", "V11_W_bursty": "Bursty sources", "V11_W_outage": "Correlated outage",
    "V11_W_multifork": "Forks on eight feeds", "V11_W_onefork": "One brief fork",
}
HOLD_WORKLOADS = [("E11-01", "S05_stolen_key"), ("E11-01", "S08_seq_reuse_bug"), ("E11-01", "S99_mixed"),
                  ("E11-02", "V11_W_hetero"), ("E11-02", "V11_W_bursty"), ("E11-02", "V11_W_outage"),
                  ("E11-02", "V11_W_multifork"), ("E11-02", "V11_W_onefork")]
W_TABLE_ROWS = HOLD_WORKLOADS[:2] + [("E11-01", "S12_beyond_horizon")] + HOLD_WORKLOADS[2:]


# ------------------------------------------------------------------ readers
def read_csv(path: Path) -> list:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def cells(campaign: str) -> dict:
    return {(r["scenario"], r["arm"], r["variant"]): r for r in read_csv(SUM / f"{campaign}_cells.csv")}


def get(c: dict, sc: str, arm: str, col: str, variant: str = "-") -> float:
    return float(c[(sc, arm, variant)][col])


def raw_rows(campaign: str) -> list:
    latest = {}
    for line in (RES / "raw" / f"{campaign}.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if "error" not in r:
            latest[(r["scenario"], r["arm"], r["seed"], r["variant"])] = r
    return list(latest.values())


def f1(x): return f"{x:.1f}"
def f2(x): return f"{x:.2f}"
def f3(x): return f"{x:.3f}"
def fc(x): return f"{x:,.0f}".replace(",", "{,}")


def table(label, caption, cols, header, rows, wide=False, size="\\footnotesize"):
    env = "table*" if wide else "table"
    body = [r if r.startswith("\\") else r + "\\\\" for r in rows]
    return "\n".join([
        f"\\begin{{{env}}}[!t]", f"\\caption{{{caption}\\label{{{label}}}}}", f"\\centering{size}",
        "\\setlength{\\tabcolsep}{4pt}", f"\\begin{{tabular}}{{{cols}}}", "\\toprule", header + "\\\\",
        "\\midrule", *body, "\\bottomrule", "\\end{tabular}", f"\\end{{{env}}}", ""])


def longtable(label, caption, cols, header, rows):
    body = [r if r.startswith("\\") else r + "\\\\" for r in rows]
    return "\n".join([
        "{\\footnotesize\\setlength{\\tabcolsep}{4pt}", f"\\begin{{longtable}}{{{cols}}}",
        f"\\caption{{{caption}\\label{{{label}}}}}\\\\", "\\toprule", header + "\\\\", "\\midrule", "\\endfirsthead",
        "\\toprule", header + "\\\\", "\\midrule", "\\endhead", "\\bottomrule", "\\endlastfoot",
        *body, "\\end{longtable}}", ""])


# ------------------------------------------------------------------ main-text tables
def factorial(c01: dict) -> str:
    groups = [
        ("Containment per event identity", [("PBTI", "--", "--", "--"), ("PBTI-R-60/10", "re-admit", "--", "one-shot"),
                                            ("PBTI-R-ev", "re-admit", "--", "event")]),
        ("Feed-level hold", [("B5-60/10", "direct", "all decided", "one-shot"),
                             ("B5-RA-60/10", "re-admit", "all decided", "one-shot"),
                             ("B5-RT0-60/10", "re-admit$^{a}$", "all decided", "one-shot"),
                             ("B5-FC-60/10", "direct", "fork cases", "one-shot"),
                             ("B5-W60-60/10", "direct", "all or 60 s", "one-shot"),
                             ("B5-RA-FC-60/10", "re-admit", "fork cases", "one-shot"),
                             ("B5-ev", "direct", "all decided", "event"),
                             ("B5-RA-ev", "re-admit", "all decided", "event"),
                             ("B5s", "none", "never", "--")]),
        ("Other responses", [("PBTI-SH", "--", "--", "--"), ("BP", "--", "--", "--")]),
    ]
    rows = []
    for title, arms in groups:
        rows.append(f"\\multicolumn{{10}}{{@{{}}l}}{{\\textit{{{title}}}}}\\\\")
        for arm, rel, res, rev in arms:
            v = lambda col: get(c01, "S99_mixed", arm, col)
            trans = v("end_W_delay") + v("end_W_interrupted")
            rows.append(f"{ARM[arm]} & {rel} & {res} & {rev} & {f1(v('O1'))} & {f1(v('O2'))} & {fc(v('NLX'))} & "
                        f"{f2(v('W'))} & {f2(trans)} & {f3(v('AV5'))}")
    cap = ("Factorial decomposition on fresh seeds: mixed workload, means per run over seeds 3001--3030 (7200 "
           "legitimate observations per run). Release: what a reviewed release does; Resume: when a forked feed stops "
           "holding new arrivals. O1, O2: final forged retained and genuine missing; NLX: record-seconds; $W$: withheld "
           "seconds per legitimate observation; trans.: its transient part (observations authoritative at the horizon). "
           "$^{a}$validity windows and freshness evaluated at receipt time. BP keeps every admitted version "
           "authoritative; PBTI-SH adds selective holds. ")
    head = ("\\textbf{Configuration} & \\textbf{Release} & \\textbf{Resume} & \\textbf{Review} & \\textbf{O1} & "
            "\\textbf{O2} & \\textbf{NLX} & \\textbf{\\textit{W} (s)} & \\textbf{trans.} & \\textbf{AV5}")
    return table("tab:factorial", cap, "@{}llllrrrrrr@{}", head, rows, wide=True)


def w_by_workload(c01: dict, c02: dict) -> str:
    rows = []
    for camp, sc in W_TABLE_ROWS:
        c = c01 if camp == "E11-01" else c02
        v = lambda arm, col: get(c, sc, arm, col)
        tr = lambda arm: v(arm, "end_W_delay") + v(arm, "end_W_interrupted")
        fin = lambda arm: v(arm, "end_W_lost_after") + v(arm, "end_W_never")
        rows.append(f"{WL[sc]} & {f2(v('PBTI', 'W'))} & {f2(tr('PBTI-R-60/10'))} & {f2(fin('PBTI-R-60/10'))} & "
                    f"{f2(tr('B5-60/10'))} & {f2(fin('B5-60/10'))} & {f2(v('B5-FC-60/10', 'W'))} & "
                    f"{f2(v('B5-ev', 'W'))}")
    cap = ("Withheld time by workload (seconds per legitimate observation; seeds 3001--3030 for the first four rows, "
           "3001--3020 for the others). trans.: observations authoritative at the horizon (delay or interruption); "
           "final: observations not authoritative at the horizon. ")
    head = ("\\textbf{Workload} & \\textbf{PBTI} & \\multicolumn{2}{c}{\\textbf{PBTI-R$_{60/10}$}} & "
            "\\multicolumn{2}{c}{\\textbf{B5$_{60/10}$}} & \\textbf{B5-FC$_{60/10}$} & \\textbf{B5$_{\\mathrm{ev}}$}\\\\\n"
            "\\cmidrule(lr){3-4}\\cmidrule(lr){5-6}\n"
            " & $W$ & trans. & final & trans. & final & $W$ & $W$")
    return table("tab:wsplit", cap, "@{}lrrrrrrr@{}", head, rows, wide=True)


def release_evidence(c05: dict) -> str:
    conds = [("none", "No release of buffered data"), ("discretionary", "Discretionary"),
             ("witness-local", "Time witness reachable from the gateway"),
             ("witness-uplink", "Time witness reachable only over the uplink")]
    scen = ["V11_REV_benign", "V11_REV_exploit", "V11_REV_understated"]
    for sc in scen:                                               # the caption's claim: B5 and PBTI-R identical
        for cond, _ in conds:
            for col in ("O1", "O2", "NLX", "W", "AV5"):
                a, b = get(c05, sc, "PBTI-R-60/10", col, cond), get(c05, sc, "B5-60/10", col, cond)
                if abs(a - b) > 1e-9:
                    raise SystemExit(f"release evidence: B5 and PBTI-R differ: {sc} {cond} {col}: {a} vs {b}")
    v = lambda sc, cond, col: get(c05, sc, "PBTI-R-60/10", col, cond)
    base = v("V11_REV_benign", "none", "O2")
    n_exp = v("V11_REV_exploit", "none", "rev_forged_emitted")
    n_und = v("V11_REV_understated", "none", "rev_forged_emitted")
    for sc, n in (("V11_REV_exploit", n_exp), ("V11_REV_understated", n_und)):    # text: "all forgeries admitted"
        if abs(v(sc, "discretionary", "O1") - n) > 1e-9:
            raise SystemExit(f"release evidence: discretionary did not admit every forgery in {sc}")
    if v("V11_REV_exploit", "witness-local", "O1") != 0 or v("V11_REV_benign", "witness-uplink", "O2") != base:
        raise SystemExit("release evidence: witness claims in the text are false")
    rows = []
    for cond, label in conds:
        rows.append(f"{label} & {fc(base - v('V11_REV_benign', cond, 'O2'))} & {fc(v('V11_REV_exploit', cond, 'O1'))} "
                    f"& {fc(v('V11_REV_understated', cond, 'O1'))} & {f2(v('V11_REV_benign', cond, 'W'))}")
    groups = defaultdict(list)                        # R2-7: intervals -- how much the 20 seeds differ in each cell
    for r in raw_rows("E11-05"):
        groups[(r["scenario"], r["arm"], r["variant"])].append(r)
    spread = {k: max(max(x[k] for x in v) - min(x[k] for x in v) for v in groups.values())
              for k in ("end_O1", "end_O2", "end_W", "end_NLX")}
    if spread["end_O1"] or spread["end_O2"]:
        raise SystemExit("release evidence: counts differ between seeds: report intervals instead")
    precomp = {r["rev_precomp_legit"] for r in raw_rows("E11-05") if r["scenario"].startswith("V11_REV")}
    if precomp != {base - v("V11_REV_benign", "discretionary", "O2")}:
        raise SystemExit(f"release evidence: discretionary recovery is not every pre-compromise observation: {precomp}")
    late = {c: base - v("V11_REV_understated", c, "O2") for c in ("discretionary", "witness-local")}
    nlx = {(sc, c): v(sc, c, "NLX") for sc in ("V11_REV_exploit", "V11_REV_understated")
           for c in ("discretionary", "witness-local")}
    cap = (f"Release of data buffered across a revocation, seeds 3001--3020. Without release, {fc(base)} genuine "
           f"observations stay quarantined. Forged admitted: backdated forgeries made authoritative, of {fc(n_exp)} "
           f"emitted with a correct compromise time and of {fc(n_und)} emitted when the declared time is 30 s late. "
           "PBTI-R and B5 gave identical values. Counts were identical in every seed; $W$ and NLX differed between "
           f"seeds by at most {spread['end_W']:.2f}~s and {spread['end_NLX']:.0f} rec-s (record-seconds). Genuine recov.\\ and "
           f"$W$ are from the benign scenario; {fc(precomp.pop())} is every withheld genuine observation signed before the "
           f"compromise. With the late compromise time, discretionary release recovered {fc(late['discretionary'])} and "
           f"the gateway witness {fc(late['witness-local'])}. Exposure (NLX, rec-s) with a correct and a late time: "
           f"discretionary {fc(nlx[('V11_REV_exploit', 'discretionary')])} and "
           f"{fc(nlx[('V11_REV_understated', 'discretionary')])}; gateway witness "
           f"{fc(nlx[('V11_REV_exploit', 'witness-local')])} and {fc(nlx[('V11_REV_understated', 'witness-local')])}. ")
    head = ("\\textbf{Release evidence} & \\textbf{Genuine} & \\multicolumn{2}{c}{\\textbf{Forged admitted}} "
            "& \\textbf{\\textit{W} (s)}\\\\\n\\cmidrule(lr){3-4}\n & \\textbf{recov.} & correct $t_c$ & late "
            "$t_c$ & benign")
    return table("tab:releaseevidence", cap, "@{}p{2.6cm}rrrr@{}", head, rows, wide=False)


# ------------------------------------------------------------------ supplement tables
def s49_review(c01: dict) -> str:
    rows = []
    for sc in ["S05_stolen_key", "S08_seq_reuse_bug", "S12_beyond_horizon", "S99_mixed"]:
        rows.append(f"\\multicolumn{{8}}{{@{{}}l}}{{\\textit{{{WL[sc]}}}}}\\\\")
        for arm in ["PBTI", "PBTI-R-60/10", "PBTI-R-ev", "B5-60/10", "B5-ev", "B5s", "B5-RA-60/10", "B5-RA-ev",
                    "B5-RT0-60/10", "B5-FC-60/10", "B5-W60-60/10", "B5-RA-FC-60/10", "BP", "PBTI-SH"]:
            v = lambda col: get(c01, sc, arm, col)
            rows.append(f"{ARM[arm]} & {f1(v('O1'))} & {f1(v('O2'))} & {fc(v('NLX'))} & {f2(v('W'))} & "
                        f"{f3(v('AV5'))} & {f3(v('end_AV5S'))} & {f1(v('end_NL_pairs_ever'))}")
    cap = ("Fresh-seed factorial, all configurations (seeds 3001--3030, means per run). AV5s: sustained availability "
           "(first available within 5 s and never withdrawn); Pairs: forged (identity, content) pairs ever "
           "authoritative. ")
    head = ("\\textbf{Configuration} & \\textbf{O1} & \\textbf{O2} & \\textbf{NLX} & \\textbf{\\textit{W}} & "
            "\\textbf{AV5} & \\textbf{AV5s} & \\textbf{Pairs}")
    return longtable("tab:S49", cap, "@{}lrrrrrrr@{}", head, rows)


def s50_new(c02: dict) -> str:
    rows = []
    for sc in ["V11_W_hetero", "V11_W_bursty", "V11_W_outage", "V11_W_multifork", "V11_W_onefork"]:
        rows.append(f"\\multicolumn{{7}}{{@{{}}l}}{{\\textit{{{WL[sc]}}}}}\\\\")
        for arm in ["PBTI", "PBTI-R-60/10", "B5-60/10", "B5-ev", "B5-RA-60/10", "B5-FC-60/10", "B5-W60-60/10", "BP"]:
            v = lambda col: get(c02, sc, arm, col)
            rows.append(f"{ARM[arm]} & {f1(v('O1'))} & {f1(v('O2'))} & {fc(v('NLX'))} & {f2(v('W'))} & "
                        f"{f2(v('end_W_delay') + v('end_W_interrupted'))} & {f3(v('AV5'))}")
    cap = "New workload configurations (seeds 3001--3020, means per run). Trans.: transient part of $W$. "
    head = ("\\textbf{Configuration} & \\textbf{O1} & \\textbf{O2} & \\textbf{NLX} & \\textbf{\\textit{W}} & "
            "\\textbf{Trans.} & \\textbf{AV5}")
    return longtable("tab:S50", cap, "@{}lrrrrrr@{}", head, rows)


def s51_replication(c1r: dict) -> str:
    arms = ["PBTI", "PBTI-R-60/10", "B5-60/10", "B5-ev", "B5s"]
    scen = sorted({sc for sc, _, _ in c1r})
    rows = []
    for sc in scen:
        for col in ("O1", "O2", "NLX", "W", "AV5"):
            vals = {round(get(c1r, sc, a, col), 9) for a in arms}
            if len(vals) != 1:
                raise SystemExit(f"replication: configurations differ in {sc} {col}: {vals}")
        v = lambda col: get(c1r, sc, "PBTI", col)
        rows.append(f"{WL[sc]} & {f1(v('O1'))} & {f1(v('O2'))} & {fc(v('NLX'))} & {f2(v('W'))} & {f3(v('AV5'))}")
    cap = (f"The other {len(scen)} workloads (seeds 3001--3010). PBTI, PBTI-R$_{{60/10}}$, B5$_{{60/10}}$, "
           "B5$_{\\mathrm{ev}}$ and B5s had identical means on every outcome in every workload. ")
    head = ("\\textbf{Workload} & \\textbf{O1} & \\textbf{O2} & \\textbf{NLX} & \\textbf{\\textit{W}} & \\textbf{AV5}")
    return table("tab:S51", cap, "@{}lrrrrr@{}", head, rows)


def s52_horizons(c03: list) -> str:
    by = {(r["scenario"], r["arm"], int(float(r["horizon_s"]))): r for r in c03}
    cls = {(r["cell"], int(r["horizon"][1:]), r["outcome"]): CLASS_SHORT[r["class"]]
           for r in read_csv(SUM / "E11-03_horizons.csv") if r["arm"] == "B5-60/10" and r["ref"] == "PBTI-R-60/10"}
    hs = sorted({k[2] for k in by})
    rows = []
    for sc in ["S05_stolen_key", "S08_seq_reuse_bug", "S12_beyond_horizon", "S99_mixed"]:
        rows.append(f"\\multicolumn{{10}}{{@{{}}l}}{{\\textit{{{WL[sc]}}}}}\\\\")
        for h in hs:
            v = lambda arm, col: float(by[(sc, arm, h)][col])
            rows.append(f"{h} s & {f2(v('PBTI', 'W'))} & {f2(v('PBTI-R-60/10', 'W'))} & {f2(v('B5-60/10', 'W'))} & "
                        f"{f2(v('B5-60/10', 'W') - v('PBTI-R-60/10', 'W'))} & "
                        f"{fc(v('B5-60/10', 'NLX') - v('PBTI-R-60/10', 'NLX'))} & "
                        f"{f1(v('B5-60/10', 'O2') - v('PBTI-R-60/10', 'O2'))} & {cls[(sc, h, 'W')]} & "
                        f"{cls[(sc, h, 'NLX')]} & {cls[(sc, h, 'O2')]}")
    cap = ("Outcomes by drain horizon (exploratory; seeds 3001--3020). $W$ in seconds, NLX in rec-s; differences and "
           "their classes (abbreviations as in Table~S53) are B5$_{60/10}$ minus PBTI-R$_{60/10}$. ")
    head = ("\\textbf{Horizon} & \\textbf{PBTI $W$} & \\textbf{PBTI-R $W$} & \\textbf{B5 $W$} & "
            "$\\Delta W$ & $\\Delta$NLX & $\\Delta$O2 & $W$ class & NLX class & O2 class")
    return longtable("tab:S52", cap, "@{}lrrrrrrlll@{}", head, rows)


PRINCIPAL = [
    ("E11-01", "S99_mixed", "B5-60/10", "PBTI-R-60/10", "W"), ("E11-01", "S99_mixed", "B5-60/10", "PBTI-R-60/10", "NLX"),
    ("E11-01", "S05_stolen_key", "B5-60/10", "PBTI-R-60/10", "W"),
    ("E11-01", "S99_mixed", "B5-ev", "PBTI-R-ev", "W"), ("E11-01", "S99_mixed", "B5-ev", "PBTI-R-ev", "NLX"),
    ("E11-01", "S99_mixed", "B5-ev", "PBTI-R-ev", "O1"), ("E11-01", "S99_mixed", "B5-RA-60/10", "B5-60/10", "W"),
    ("E11-01", "S99_mixed", "B5-FC-60/10", "B5-60/10", "W"), ("E11-01", "S99_mixed", "BP", "PBTI", "O1"),
    ("E11-01", "S99_mixed", "BP", "PBTI", "NLX"), ("E11-02", "V11_W_onefork", "B5-FC-60/10", "B5-60/10", "W"),
    ("E11-02", "V11_W_multifork", "B5-60/10", "PBTI", "W"),
]
CLASS_SHORT = {"identical": "ident.", "equivalent within margin": "equiv.",
               "equivalent within margin (significant difference)": "equiv.$^{s}$", "better beyond margin": "better",
               "worse beyond margin": "worse", "different, within margin": "unresolved", "inconclusive": "inconcl."}


def s53_margins(report: dict, mc: list) -> str:
    rows = []
    mults = [0.25, 0.5, 1.0, 2.0, 4.0]
    for camp in ("E11-01", "E11-02"):
        counts = {s["multiplier"]: s for s in report["margin_sensitivity"] if s["campaign"] == camp}
        for label, keys in (("better beyond", ["BETTER"]), ("worse beyond", ["WORSE"]), ("identical or equivalent",
                             ["id", "eq", "eq*"]), ("unresolved or inconclusive", ["diff<m", "incon"])):
            rows.append(f"{camp}: {label} & " + " & ".join(str(sum(counts[m].get(k, 0) for k in keys)) for m in mults))
    rows.append("\\midrule")
    idx = {(r["campaign"], r["cell"], r["arm"], r["ref"], r["outcome"], float(r["multiplier"])): r["class"] for r in mc}
    for camp, sc, a, b, code in PRINCIPAL:
        rows.append(f"{WL[sc]}: {ARM[a]} $-$ {ARM[b]}, {code} & " +
                    " & ".join(CLASS_SHORT[idx[(camp, sc, a, b, code, m)]] for m in mults))
    cap = ("Sensitivity of the mechanical classification to the margins (exploratory): classification counts per "
           "campaign, and the class of the comparisons on which the revised conclusions rest, at 0.25 to 4 times the "
           "prespecified margins. ")
    head = "\\textbf{Comparison} & $\\times$0.25 & $\\times$0.5 & $\\times$1 & $\\times$2 & $\\times$4"
    return longtable("tab:S53", cap, "@{}p{7.2cm}rrrrr@{}", head, rows)


def s54_rare(c01: dict, c02: dict) -> str:
    rows = []
    longest = {}
    for camp in ("E11-01", "E11-02"):
        for x in raw_rows(camp):
            k = (camp, x["scenario"], x["arm"])
            longest[k] = max(longest.get(k, 0.0), x["end_NL_max_s"])
    for camp, sc, c in [("E11-01", "S05_stolen_key", c01), ("E11-01", "S08_seq_reuse_bug", c01),
                        ("E11-01", "S99_mixed", c01), ("E11-02", "V11_W_onefork", c02),
                        ("E11-02", "V11_W_multifork", c02)]:
        for arm in ["PBTI", "B5-60/10", "B5-ev", "BP"]:
            r = c[(sc, arm, "-")]
            rows.append(f"{WL[sc]} & {ARM[arm]} & {r['runs_with_forged_retained']}/{r['n']} & "
                        f"[{float(r['p_forged_run_lo95']):.3f}, {float(r['p_forged_run_hi95']):.3f}] & "
                        f"{fc(float(r['max_forged_retained']))} & {f1(float(r['end_NL_pairs_ever']))} & "
                        f"{fc(float(r['end_NL_p95_s']))} & {fc(longest[(camp, sc, arm)])}")
    cap = ("Rare events and tails: runs retaining at least one forgery with the exact (Clopper--Pearson) two-sided "
           "95\\% interval, the largest number retained in any run, forged pairs ever authoritative, and the duration (s) "
           "for which a forged pair was authoritative: the mean over runs of each run's 95th percentile and the longest "
           "in any run. ")
    head = ("\\textbf{Workload} & \\textbf{Config.} & \\textbf{Runs} & \\textbf{95\\% CI} & \\textbf{Max O1} & "
            "\\textbf{Pairs} & \\textbf{p95 s} & \\textbf{Max s}")
    return table("tab:S54", cap, "@{}llrlrrrr@{}", head, rows, wide=True)


def s55_impersonation(c08: dict) -> str:
    rows = []
    arms = ["PBTI", "PBTI-SH", "B5-60/10", "B5-ev"]
    for d in (10, 80, 150):
        for q in ("0.0", "0.5", "1.0"):
            for mode, label in (("cons", "consistent"), ("leaky", "not re-linked")):
                sc = f"V11_IMP"
                var = f"D{d}-q{q}-{mode}"
                o1 = {round(get(c08, sc, a, "O1", var), 9) for a in arms}
                if len(o1) != 1:
                    raise SystemExit(f"impersonation: O1 differs between configurations at {var}: {o1}")
                v = lambda a, col: get(c08, sc, a, col, var)
                rows.append(f"{d} & {q} & {label} & {f1(v('PBTI', 'O1'))} & " +
                            " & ".join(fc(v(a, 'NLX')) for a in arms))
    cap = ("Impersonation boundary (exploratory, seeds 3001--3010): two devices impersonated for the stated duration; "
           "$q$: probability that the genuine version also reaches the verifier; consistent: the forger chains its own "
           "statements. Final forged observations (O1) were the same for every configuration at every point; NLX in "
           "rec-s (record-seconds). ")
    head = ("\\textbf{s} & $q$ & \\textbf{Forger} & \\textbf{O1} & \\textbf{PBTI} & \\textbf{PBTI-SH} & "
            "\\textbf{B5$_{60/10}$} & \\textbf{B5$_{\\mathrm{ev}}$}")
    return table("tab:S55", cap, "@{}rrlrrrrr@{}", head, rows)      # 18 rows: a float (a longtable here lost rows)


def s56_hardening(c09: dict) -> str:
    scen = sorted({sc for sc, _, _ in c09})
    rows, same = [], 0
    for sc in scen:
        a = tuple(round(get(c09, sc, "PBTI", col), 6) for col in ("O1", "O2", "NLX", "W", "AV5"))
        b = tuple(round(get(c09, sc, "PBTI-H", col), 6) for col in ("O1", "O2", "NLX", "W", "AV5"))
        if a == b:
            same += 1
            continue
        rows.append(f"{WL[sc]} & {f1(a[0])} & {f1(b[0])} & {f1(a[1])} & {f1(b[1])} & {fc(a[2])} & {fc(b[2])}")
    cap = (f"Identity hardening (PBTI-H: mandatory predecessor link, epoch advance at most one; exploratory, seeds "
           f"3001--3005). Workloads whose outcomes differ are listed; the other {same} of {len(scen)} were identical on "
           "every outcome. ")
    head = ("\\textbf{Workload} & \\multicolumn{2}{c}{\\textbf{O1}} & \\multicolumn{2}{c}{\\textbf{O2}} & "
            "\\multicolumn{2}{c}{\\textbf{NLX}}\\\\\n & PBTI & -H & PBTI & -H & PBTI & -H")
    return table("tab:S56", cap, "@{}lrrrrrr@{}", head, rows)


def s57_multiverifier(c10: dict) -> str:
    rows = []
    for sc in ["S05_stolen_key", "S06_replay", "S11_disconnect_recover", "S99_mixed"]:
        for arm in ["PBTI", "MV-part4", "MV-rr4", "MV-rand4"]:
            r = c10[(sc, arm, "-")]
            rows.append(f"{WL[sc]} & {ARM[arm]} & {f1(float(r['O1']))} & {f1(float(r['O2']))} & {f2(float(r['W']))} & "
                        f"{f1(float(r['dup_auth']))}")
    cap = ("Four verifier instances with separate evidence state (exploratory, seeds 3001--3010): routing by device "
           "(MV-part4), round robin (MV-rr4) and random (MV-rand4), against one verifier (PBTI). Dup: observations "
           "authoritative more than once. ")
    head = ("\\textbf{Workload} & \\textbf{Deployment} & \\textbf{O1} & \\textbf{O2} & \\textbf{\\textit{W}} & "
            "\\textbf{Dup}")
    return table("tab:S57", cap, "@{}llrrrr@{}", head, rows)


def s48_complexity(x: dict, host: str = "one laptop") -> str:
    rows = ["\\multicolumn{6}{@{}l}{\\textit{Admission against registry size (M1)}}\\\\",
            "Committed before & Median $\\mu$s & p90 $\\mu$s & & &"]
    for r in x["M1_admission"]:
        rows.append(f"{fc(r['committed_before'])} & {f1(r['median_us'])} & {f1(r['p90_us'])} & & &")
    rows += ["\\midrule", "\\multicolumn{6}{@{}l}{\\textit{Revocation with compromise time (M2, M6)}}\\\\",
             "$n$ per credential $\\times$ credentials & Tainted ($fnc$) & State changes & Window versions & Taint ms & "
             "Recompute ms"]
    for r in x["M2_revocation"] + x["M6_credentials"]:
        expect = round(r["tainted_fraction"] * r["n_per_credential"] * r["credentials"])
        if r["identities_tainted"] != expect:
            raise SystemExit(f"complexity: tainted {r['identities_tainted']} != fnc {expect}")
        rows.append(f"{fc(r['n_per_credential'])} $\\times$ {r['credentials']} & {fc(r['identities_tainted'])} & "
                    f"{fc(r['registry_state_changes'])} & {fc(r['derived_versions_emitted'])} & "
                    f"{f2(r['apply_taints_ms'])} & {f2(r['emit_ms'])}")
    rows += ["\\midrule", "\\multicolumn{6}{@{}l}{\\textit{Window recomputation (M3) and gap closure (M4)}}\\\\",
             "Window members $m$ & Recompute ms & Missing $g$ & Declared lost & Slot changes &"]
    for a, b in zip(x["M3_window"], x["M4_gap"]):
        if b["declared_lost"] != b["missing_sequence_numbers"]:
            raise SystemExit("complexity: declared lost != g")
        rows.append(f"{fc(a['window_members'])} & {f2(a['recompute_ms'])} & {fc(b['missing_sequence_numbers'])} & "
                    f"{fc(b['declared_lost'])} & {fc(b['slot_state_changes'])} &")
    rows += ["\\midrule", "\\multicolumn{6}{@{}l}{\\textit{Reviewed release against open cases (M5)}}\\\\",
             "Open cases $r$ & PBTI-R median $\\mu$s & PBTI-R total ms & B5 median $\\mu$s & B5 total ms &"]
    by = defaultdict(dict)
    for r in x["M5_review"]:
        by[r["open_cases"]][r["system"]] = r
    for n, v in sorted(by.items()):
        rows.append(f"{fc(n)} & {f1(v['PBTI-R']['median_us'])} & {f1(v['PBTI-R']['total_ms'])} & "
                    f"{f1(v['B5']['median_us'])} & {f1(v['B5']['total_ms'])} &")
    s = x["log_log_slopes"]
    cap = (f"Cost of lifecycle operations on the real verifier ({host}). State counts equal the formulas of the "
           "article (tainted identities $= fnc$ with $f = 0.5$; positions declared lost $= g$). Log--log slopes: "
           f"admission time against registry size {s['admission_median_vs_registry']:.2f}; taint processing against "
           f"$n$ {s['apply_taints_vs_n']:.2f}; window recomputation against $n$ {s['emit_vs_n']:.2f} and against "
           f"window size {s['recompute_vs_window']:.2f}; median release time against open cases "
           f"{s['release_median_vs_cases_pbtir']:.2f} (PBTI-R) and {s['release_median_vs_cases_b5']:.2f} (B5). ")
    return longtable("tab:S48", cap, "@{}lrrrrr@{}", "\\textbf{Measure} & & & & &", rows)


# ------------------------------------------------------------------ derived values quoted in the text
def decomposition_intervals() -> dict:
    """R2-12: sustained availability and the transient/final split of W for the principal comparison, B5 minus
    PBTI-R (both one-shot 60/10), paired by seed, with the frozen analysis' seeded bootstrap.  Descriptive: the measures
    were prespecified, these intervals were not."""
    sys.path.insert(0, str(ROOT / "analysis"))
    import analyze_v4 as R                                                    # the frozen statistics
    rows = raw_rows("E11-01")
    out = {}
    for short, sc in (("mix", "S99_mixed"), ("e5", "S05_stolen_key")):
        arm = {a: {r["seed"]: r for r in rows if r["scenario"] == sc and r["arm"] == a}
               for a in ("B5-60/10", "PBTI-R-60/10")}
        seeds = sorted(set(arm["B5-60/10"]) & set(arm["PBTI-R-60/10"]))
        if len(seeds) != 30:
            raise SystemExit(f"{sc}: {len(seeds)} paired seeds, expected 30")
        for name, f in (("av5s", lambda r: r["end_AV5S"]), ("wt", lambda r: r["end_W_delay"] + r["end_W_interrupted"]),
                        ("wf", lambda r: r["end_W_lost_after"] + r["end_W_never"])):
            a = [f(arm["B5-60/10"][s]) for s in seeds]
            b = [f(arm["PBTI-R-60/10"][s]) for s in seeds]
            d = [x - y for x, y in zip(a, b)]
            lo, hi = R.boot(d, key=f"V11|E11-01|descriptive|{name}|{sc}|B5-60/10|PBTI-R-60/10")[95]
            out.update({f"{short}_{name}_b5": sum(a) / len(a), f"{short}_{name}_pbtir": sum(b) / len(b),
                        f"{short}_{name}_diff": sum(d) / len(d), f"{short}_{name}_lo": lo, f"{short}_{name}_hi": hi})
    return out


def derived(c01: dict, c02: dict, c03: list, c09: dict) -> dict:
    out: dict = decomposition_intervals()
    scen9 = sorted({sc for sc, _, _ in c09})
    out["hardening_workloads"] = len(scen9)
    out["hardening_identical_workloads"] = sum(
        all(abs(get(c09, sc, "PBTI", col) - get(c09, sc, "PBTI-H", col)) < 1e-9
            for col in ("O1", "O2", "NLX", "W", "AV5")) for sc in scen9)
    per_run_final, mean_final, trans_gap, ev_gap, ev_gap_new = [], [], [], [], []
    raws = {"E11-01": raw_rows("E11-01"), "E11-02": raw_rows("E11-02")}
    for camp, sc in HOLD_WORKLOADS:
        c = c01 if camp == "E11-01" else c02
        by = defaultdict(dict)
        for r in raws[camp]:
            if r["scenario"] == sc:
                by[r["arm"]][r["seed"]] = r
        final = lambda r: r["end_W_lost_after"] + r["end_W_never"]
        d = [final(by["B5-60/10"][s]) - final(by["PBTI-R-60/10"][s]) for s in sorted(by["B5-60/10"])]
        per_run_final += [abs(x) for x in d]
        mean_final.append(abs(sum(d) / len(d)))
        tr = lambda arm: get(c, sc, arm, "end_W_delay") + get(c, sc, arm, "end_W_interrupted")
        trans_gap.append(tr("B5-60/10") - tr("PBTI-R-60/10"))
        if camp == "E11-01":                                        # matched event-driven review on both sides
            ev_gap.append(abs(get(c, sc, "B5-ev", "W") - get(c, sc, "PBTI-R-ev", "W")))
        else:                               # no event-driven PBTI-R arm: valid only if review never changed PBTI's W
            if abs(get(c, sc, "PBTI-R-60/10", "W") - get(c, sc, "PBTI", "W")) > 1e-9:
                raise SystemExit(f"text says per-identity W did not depend on review; false for {sc}")
            ev_gap_new.append(abs(get(c, sc, "B5-ev", "W") - get(c, sc, "PBTI", "W")))
    out["n_hold_workloads"] = len(HOLD_WORKLOADS)
    out["final_gap_mean_max_s"] = max(mean_final)
    out["final_gap_run_max_s"] = max(per_run_final)
    out["transient_gap_min_s"] = min(trans_gap)
    out["transient_gap_max_s"] = max(trans_gap)
    out["ev_w_gap_max_s"] = max(ev_gap)
    out["ev_w_gap_new_max_s"] = max(ev_gap_new)
    out["n_new_workloads"] = len(ev_gap_new)
    red = []
    for camp, sc in HOLD_WORKLOADS:
        c = c01 if camp == "E11-01" else c02
        for arm in ("B5-FC-60/10", "B5-W60-60/10"):
            red.append(get(c, sc, "B5-60/10", "W") - get(c, sc, arm, "W"))
            if get(c, sc, arm, "W") <= get(c, sc, "PBTI-R-60/10", "W"):
                raise SystemExit(f"text says no resume rule closes the gap; false for {camp} {sc} {arm}")
    out["resume_w_reduction_min_s"] = min(red)
    out["resume_w_reduction_max_s"] = max(red)
    out["av5s_gap_max"] = max(abs(float(r["AV5"]) - float(r["end_AV5S"])) for c in (c01, c02)
                              for r in c.values() if r.get("end_AV5S"))
    by3 = {(r["scenario"], r["arm"], int(float(r["horizon_s"]))): float(r["W"]) for r in c03}
    gaps = [by3[(sc, "B5-60/10", h)] - by3[(sc, "PBTI-R-60/10", h)] for sc, a, h in by3
            if a == "B5-60/10" and sc != "S12_beyond_horizon"]
    out["horizon_w_gap_min_s"] = min(gaps)
    out["horizon_w_gap_max_s"] = max(gaps)
    return out


def main():
    args = sys.argv[1:]
    opt = {}
    for k in ("--complexity", "--host-phrase"):
        if k in args:
            i = args.index(k)
            opt[k] = args[i + 1]
            del args[i:i + 2]
    out = Path(args[0])
    complexity = Path(opt.get("--complexity", RES / "E11-07_complexity.json"))
    out.mkdir(parents=True, exist_ok=True)
    c01, c1r, c02 = cells("E11-01"), cells("E11-01R"), cells("E11-02")
    c05, c08, c09, c10 = cells("E11-05"), cells("E11-08"), cells("E11-09"), cells("E11-10")
    c03 = read_csv(SUM / "E11-03_cells.csv")
    report = json.loads((SUM / "v11_analysis_report.json").read_text(encoding="utf-8"))
    mc = read_csv(RES / "exploratory" / "margin_classes.csv")
    tables = {
        "tab_factorial": factorial(c01), "tab_wsplit": w_by_workload(c01, c02),
        "tabS48_complexity": s48_complexity(json.loads(complexity.read_text(encoding="utf-8")),
                                            opt.get("--host-phrase", "one laptop")),
        "tab_releaseevidence": release_evidence(c05), "tabS49_review": s49_review(c01), "tabS50_new": s50_new(c02),
        "tabS51_replication": s51_replication(c1r), "tabS52_horizons": s52_horizons(c03),
        "tabS53_margins": s53_margins(report, mc), "tabS54_rare": s54_rare(c01, c02),
        "tabS55_impersonation": s55_impersonation(c08), "tabS56_hardening": s56_hardening(c09),
        "tabS57_multiverifier": s57_multiverifier(c10),
    }
    for name, tex in tables.items():
        (out / f"{name}.tex").write_text("% generated by analysis/v11/make_main_tables.py -- do not edit\n" + tex,
                                         encoding="utf-8", newline="\n")
    d = derived(c01, c02, c03, c09)
    kept, leaky, none_at_full = [], [], []
    for dur in (10, 80, 150):
        forged = get(c08, "V11_IMP", "PBTI", "O1", f"D{dur}-q0.0-cons")
        made = get(c08, "V11_IMP", "PBTI", "O2", f"D{dur}-q0.0-cons")   # every genuine one suppressed = forgeries made
        if abs(made - forged - 2) > 1e-9:
            raise SystemExit(f"impersonation: text says all but the last forgery per device; D{dur}: {forged}/{made}")
        kept.append(100.0 * get(c08, "V11_IMP", "PBTI", "O1", f"D{dur}-q0.5-cons") / made)
        leaky += [get(c08, "V11_IMP", a, "O1", f"D{dur}-q{q}-leaky") for q in ("0.0", "0.5", "1.0")
                  for a in ("PBTI", "PBTI-SH", "B5-60/10", "B5-ev")]
        none_at_full.append(get(c08, "V11_IMP", "PBTI", "O1", f"D{dur}-q1.0-cons"))
        for a in ("PBTI-SH", "B5-60/10", "B5-ev"):
            if abs(get(c08, "V11_IMP", a, "O1", f"D{dur}-q0.0-cons") - forged) > 1e-9:
                raise SystemExit("impersonation: configurations differ with no genuine data")
    if any(leaky) or any(none_at_full):
        raise SystemExit("impersonation: text claims (leaky caught, q=1 none retained) are false")
    d["imp_q05_retained_min_pct"], d["imp_q05_retained_max_pct"] = min(kept), max(kept)
    held = sum(bool(p["held"]) for p in report["predictions"])
    d["predictions_held"], d["predictions_total"] = held, len(report["predictions"])
    d["runs_total"] = sum(v["runs"] for v in report["campaigns"].values())
    d["audits_total"] = sum(v.get("audits", 0) for v in report["campaigns"].values())
    d["audits_failed"] = sum(v.get("audits_failed", 0) for v in report["campaigns"].values())
    (RES / "exploratory").mkdir(exist_ok=True)
    (RES / "exploratory" / "derived.json").write_text(json.dumps(d, indent=1), encoding="utf-8")
    print(json.dumps(d, indent=1))


if __name__ == "__main__":
    main()
