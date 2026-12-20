#!/usr/bin/env python3
"""LaTeX supplement tables for the deterministic V11 experiments, generated from their result files.
usage: python3 analysis/v11/make_supp_tables.py OUT_DIR"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "results" / "v11"

CHANGE_LABEL = {
    "none": "no change (control)",
    "revoke_device_tcomp_after": "device key revoked, $t_{\\mathrm{comp}}$ after arrival",
    "revoke_device_tcomp_before": "device key revoked, $t_{\\mathrm{comp}}$ before arrival",
    "revoke_device_no_tcomp": "device key revoked, no $t_{\\mathrm{comp}}$",
    "revoke_relay_tcomp_after": "relay key revoked, $t_{\\mathrm{comp}}$ after arrival",
    "revoke_relay_tcomp_before": "relay key revoked, $t_{\\mathrm{comp}}$ before arrival",
    "policy_removes_path": "policy removes the relay path",
    "device_deactivated": "device deactivated in policy",
    "relay_key_expires": "relay key expires (beyond grace)",
    "device_key_expires": "device key expires (beyond grace)",
}
CASE_LABEL = {
    "seq_jump_far": "far sequence jump (+10{,}000), no predecessor link",
    "seq_jump_far_with_prev": "far sequence jump (+10{,}000), with a link",
    "seq_jump_near": "near sequence jump (+50)",
    "epoch_plus_1": "forged epoch advance +1",
    "epoch_plus_5": "forged epoch advance +5",
    "gapfill_no_prev": "gap fill without predecessor link (successors suppressed)",
    "gapfill_with_prev": "gap fill naming the correct predecessor",
    "benign_reboot": "benign reboot",
    "benign_loss": "benign loss of one message",
    "benign_double_reboot_one_lost": "two reboots, one epoch lost",
}


def table(label, caption, cols, header, rows):
    return "\n".join([
        "\\begin{table}[!htbp]", "\\centering\\footnotesize", f"\\caption{{{caption}\\label{{{label}}}}}",
        f"\\begin{{tabular}}{{{cols}}}", "\\toprule", header + "\\\\", "\\midrule", *[r + "\\\\" for r in rows],
        "\\bottomrule", "\\end{tabular}", "\\end{table}", ""])


def release_traces():
    d = json.loads((RES / "E11-06_release_traces.json").read_text())
    by = {(c["config"], c["change"]): c["observed"] for c in d["cases"]}
    sym = {"R": "released", "X": "refused"}
    rows = [f"{lab} & " + " & ".join(sym[by[(cfg, ch)]] for cfg in ("PBTI-R", "B5-direct", "B5-RA", "B5-RT0"))
            for ch, lab in CHANGE_LABEL.items()]
    cap = ("Release of an observation held across an authorization change (deterministic traces on the real verifier; "
           f"{d['as_expected']}/{d['total']} outcomes as stated before execution). B5: comparator as specified; B5-RA: "
           "re-admission at release; B5-RT0: re-admission with validity windows and freshness at receipt time; a device "
           "key revoked with a compromise time before arrival is tainted in every configuration. ")
    return table("tab:S45", cap, "lcccc", "Change while held & PBTI-R & B5 & B5-RA & B5-RT0", rows)


def identity_controls():
    d = json.loads((RES / "E11-09_identity_controls.json").read_text())
    by = {(c["system"], c["case"]): c["observed"] for c in d["cases"]}

    def cell(o, benign):
        forged, current, lost = o
        if benign:
            return f"{lost} genuine lost" if lost else "no loss"
        s = "forged admitted" if forged else "forged refused"
        if current:
            s += ", current value forged"
        if lost:
            s += f", {lost} genuine lost"
        return s
    rows = [f"{lab} & {cell(by[('PBTI', c)], c.startswith('benign'))} & {cell(by[('PBTI-H', c)], c.startswith('benign'))}"
            for c, lab in CASE_LABEL.items()]
    legacy = json.loads((RES / "legacy_handover.json").read_text())
    bad = {(r["from"], r["to"], r["handover_at_ms"]) for r in legacy
           if not r["namespace_fix"] and "STALE_EPOCH" in r["new_gateway_dispositions"]}
    fixed_bad = [r for r in legacy if r["namespace_fix"] and "STALE_EPOCH" in r["new_gateway_dispositions"]]
    assert bad == {("g2", "g1", 3_700_000)} and not fixed_bad, (bad, fixed_bad)
    cap = ("Identity and epoch control traces, PBTI as evaluated and with optional controls (mandatory predecessor link, "
           f"epoch advance $\\le 1$, sequence jump $\\le 120$); {d['as_expected']}/{d['total']} outcomes as stated before "
           "execution. Separate hand-over traces for a legacy device: after a hand-over to a lower-numbered gateway more "
           "than the epoch drain after the previous epoch opened, PBTI quarantined the new gateway's genuine data as "
           "stale; a namespace-aware epoch check did not. ")
    return table("tab:S46", cap, "p{4.6cm}p{4.6cm}p{4.6cm}", "Case & PBTI & PBTI with controls", rows)


def crash():
    d = json.loads((RES / "E11-12_crash_recovery.json").read_text())
    stages = ["mid_transaction", "before_commit", "after_commit", "between_commits"]
    names = {"mid_transaction": "during a transaction", "before_commit": "before commit", "after_commit": "after commit",
             "between_commits": "between commits"}
    checks = ["evidence_is_reference_prefix", "state_matches_reference_prefix", "audit_pass",
              "after_redelivery_matches_reference"]
    rows = []
    for s in stages:
        cs = [c for c in d["cases"] if c.get("stage") == s]
        rows.append(f"{names[s]} & {len(cs)} & " + " & ".join(f"{sum(bool(c[k]) for c in cs)}/{len(cs)}" for k in checks))
    hist = [c for c in d["cases"] if str(c.get("stage", "")).startswith("historical")]
    cap = ("Crash injection on the durable store (three mixed-workload streams, group commit every "
           f"{d['group_size']} receipts). Columns: recovered evidence log is a prefix of an uninterrupted run; recovered "
           "state equals that run after the same receipts; independent audit passes; state after redelivery of "
           "unacknowledged messages equals the uninterrupted run. The historical store (blobs only), crashed the same "
           f"way, retained {sum(c['evidence_records_durable'] for c in hist)} evidence records in {len(hist)} runs. ")
    return table("tab:S47", cap, "lrcccc", "Crash point & Runs & Log prefix & State & Audit & Redelivery", rows)


def main():
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    for name, fn in (("tabS45_release.tex", release_traces), ("tabS46_identity.tex", identity_controls),
                     ("tabS47_crash.tex", crash)):
        (out / name).write_text("% generated by analysis/v11/make_supp_tables.py -- do not edit\n" + fn())
        print("written", out / name)


if __name__ == "__main__":
    main()
