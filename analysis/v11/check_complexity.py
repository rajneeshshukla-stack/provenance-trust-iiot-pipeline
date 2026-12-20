#!/usr/bin/env python3
"""E11-07: do the measured state-change counts equal the formulas implied by the workload (Reviewer 2 point 6)?

Workload (experiments/v11/complexity.py): c credentials, one device each, n observations per device 1 s apart from
t0 = 1 s; revocation with a compromise time such that the last fraction f is tainted; derived values over windows of
W ms.  Expected: identities tainted = registry slot changes = c*f*n; derived versions re-emitted = c * (number of
windows the tainted span touches); gap closure of g numbers: g declared lost, one slot change; review of r open cases:
r released.  Exit status 1 and a list of mismatches if any measured count differs.

usage: python3 analysis/v11/check_complexity.py [results/v11/E11-07_complexity.json]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def expected_revocation(row: dict) -> dict:
    c, n, f, w = row["credentials"], row["n_per_credential"], row["tainted_fraction"], row["window_ms"]
    first = 1_000 + int(n * (1 - f)) * 1_000            # first tainted observation time (ms), the compromise time
    last = 1_000 + (n - 1) * 1_000
    tainted = c * (n - int(n * (1 - f)))
    return {"identities_tainted": tainted, "registry_state_changes": tainted,
            "derived_versions_emitted": c * (last // w - first // w + 1)}


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "results" / "v11" / "E11-07_complexity.json"
    d = json.loads(path.read_text(encoding="utf-8"))
    bad, checked = [], 0
    for block in ("M2_revocation", "M6_credentials"):
        for row in d[block]:
            for key, want in expected_revocation(row).items():
                checked += 1
                if row[key] != want:
                    bad.append((block, row["credentials"], row["n_per_credential"], key, row[key], want))
    for row in d["M4_gap"]:
        for key, want in (("declared_lost", row["missing_sequence_numbers"]), ("slot_state_changes", 1)):
            checked += 1
            if row[key] != want:
                bad.append(("M4_gap", row["missing_sequence_numbers"], key, row[key], want))
    for row in d["M5_review"]:
        checked += 1
        if row["released"] != row["open_cases"]:
            bad.append(("M5_review", row["system"], row["open_cases"], "released", row["released"]))
    print(f"{checked} counts checked, {len(bad)} differ from the formulas")
    for b in bad:
        print("  ", b)
    if any("evidence_records_added" in r for r in d["M2_revocation"]):
        print("evidence records added per revocation:",
              sorted({(r["credentials"], r["n_per_credential"], r["evidence_records_added"])
                      for r in d["M2_revocation"] + d["M6_credentials"]}))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
