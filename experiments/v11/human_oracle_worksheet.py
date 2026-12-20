#!/usr/bin/env python3
"""R2-4, author step: a worksheet of the 40 release traces (E11-06) without the AI-stated expected outcomes, and a
scorer for the authors' hand-derived answers.

usage: python3 experiments/v11/human_oracle_worksheet.py write OUT.csv
       python3 experiments/v11/human_oracle_worksheet.py score FILLED.csv
Fill the column `your_outcome` with R (the held observation is authoritative at the end) or X (it is not), deriving
each from the specification (docs/PROTOCOL_SPECIFICATION.md and docs/BASELINES.md) before reading any result, test,
article, report or code file (see the verification guide).
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_authz_traces as R  # noqa: E402  (trace definitions; its EXPECTED table is not used here)

CONFIG = {
    "B5-direct": "Feed-level comparator as specified: releasing a held observation does not re-run admission.",
    "B5-RA": "Feed-level comparator whose release re-runs admission at release time.",
    "B5-RT0": "Feed-level comparator whose release re-runs admission, judging key validity and freshness at receipt time.",
    "PBTI-R": "Per-identity containment: release re-runs admission with only the quarantine reason waived.",
}
CHANGE = {
    "none": "no change",
    "revoke_device_tcomp_after": "device key dk-d1 revoked; declared compromise 5 s after the message arrived",
    "revoke_device_tcomp_before": "device key dk-d1 revoked; declared compromise 1 s before the message arrived",
    "revoke_device_no_tcomp": "device key dk-d1 revoked; no compromise time declared",
    "revoke_relay_tcomp_after": "gateway key wk-g1 revoked; declared compromise 5 s after the message arrived",
    "revoke_relay_tcomp_before": "gateway key wk-g1 revoked; declared compromise 1 s before the message arrived",
    "policy_removes_path": "policy change: gateway g1 may no longer relay device d1",
    "device_deactivated": "device d1 deactivated",
    "relay_key_expires": "gateway key wk-g1 expires at 12 s (rotation grace 5 s)",
    "device_key_expires": "device key dk-d1 expires at 12 s (rotation grace 5 s)",
}


def timeline(config: str, change: str) -> str:
    tr, held, _ = R.trace(change, config)
    out = []
    for e in tr["events"]:
        s = e["t"] / 1000
        if e["type"] == "msg":
            tag = " = HELD OBSERVATION" if e["id"] == held else ""
            out.append(f"{s:g}s {e['mode']} {e['did']} seq {e['seq']} value {e['value']} "
                       f"(produced {e['ts'] / 1000:g}s, follows {e['prev_msg'] or '-'}, id {e['id']}){tag}")
        elif e["type"] == "review":
            out.append(f"{s:g}s authorized reviewer releases the held observation")
        else:
            out.append(f"{s:g}s {CHANGE[change]}")
    if change.endswith("_key_expires"):
        out.append(f"(expiry: {CHANGE[change]})")
    return "; ".join(out)


def cases():
    for config in CONFIG:
        for change in R.CHANGES:
            yield config, change


def main() -> int:
    mode, path = sys.argv[1], Path(sys.argv[2])
    if mode == "write":
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["case", "configuration", "release_semantics", "change", "events", "your_outcome", "notes"])
            for i, (config, change) in enumerate(cases(), 1):
                w.writerow([i, config, CONFIG[config], CHANGE[change], timeline(config, change), "", ""])
        print(f"{path}: {sum(1 for _ in cases())} cases; no expected or observed outcome included")
        return 0
    observed = {(c["config"], c["change"]): c["observed"]
                for c in json.loads((ROOT / "results" / "v11" / "E11-06_release_traces.json").read_text())["cases"]}
    by_name = {v: k for k, v in CHANGE.items()}
    rows = list(csv.DictReader(open(path, newline="", encoding="utf-8-sig")))
    done = [r for r in rows if r["your_outcome"].strip().upper() in ("R", "X")]
    diff = [r for r in done if r["your_outcome"].strip().upper() != observed[(r["configuration"], by_name[r["change"]])]]
    print(f"answered {len(done)} of {len(rows)}; disagreements with the implementation: {len(diff)}")
    for r in diff:
        print(f"  case {r['case']}: {r['configuration']}, {r['change']}: you {r['your_outcome'].strip().upper()}, "
              f"implementation {observed[(r['configuration'], by_name[r['change']])]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
