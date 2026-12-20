#!/usr/bin/env python3
"""Verify the preregistration freeze files: every listed file must still have the recorded SHA-256."""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sha = lambda rel: hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()
# changes made after registration, each pinned to both hashes and with a byte-exact copy of the registered file
corr_path = ROOT / "research" / "CORRECTIONS.json"
CORR = json.loads(corr_path.read_text(encoding="utf-8")) if corr_path.exists() else {}


def documented(path: str, registered: str) -> bool:
    c = CORR.get(path)
    return bool(c and c["registered_sha256"] == registered and sha(path) == c["corrected_sha256"]
                and sha(c["evaluated_copy"]) == registered)


res = {}
for hf in ("research/V4/PREREGISTRATION_V4.sha256", "research/V4/PREREGISTRATION_V4_AMENDMENT_1.sha256"):
    lines = [l for l in (ROOT / hf).read_text().splitlines() if l and not l.startswith("#")]
    diff = [(p, h) for h, p in (l.split(None, 1) for l in lines) if sha(p) != h]
    res[hf] = {"files": len(lines), "changed": [p for p, h in diff if not documented(p, h)],
               "documented_corrections": [p for p, h in diff if documented(p, h)]}
print(json.dumps(res, indent=1))
sys.exit(1 if any(v["changed"] for v in res.values()) else 0)
