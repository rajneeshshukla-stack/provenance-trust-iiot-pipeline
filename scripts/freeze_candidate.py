#!/usr/bin/env python3
"""Record the frozen candidate (Amendment 06): the whole-source digest and the hashes of the files the corrections changed,
together with the final verification summary they were checked against.  Run only after
analysis/v11/make_final_summary.py has passed, with src/ committed.  `scripts/freeze_candidate.py --check` exits 0 only if
src/ is byte-identical to the recorded candidate (used by the performance runner before every campaign).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REC = ROOT / "research" / "CANDIDATE_FREEZE.json"


def source_digest() -> str:                            # the digest the campaign manifests record (experiments/run_campaign.py)
    h = hashlib.sha256()
    for p in sorted((ROOT / "src").rglob("*.py")):
        h.update(p.relative_to(ROOT).as_posix().encode())
        h.update(p.read_bytes())
    return h.hexdigest()


def sha(p: str) -> str:
    return hashlib.sha256((ROOT / p).read_bytes()).hexdigest()


def main() -> int:
    if "--check" in sys.argv:
        if not REC.exists():
            print("no frozen candidate is recorded (research/CANDIDATE_FREEZE.json)")
            return 1
        rec = json.loads(REC.read_text(encoding="utf-8"))
        now = source_digest()
        print("frozen candidate" if now == rec["source_sha256"] else f"src/ differs from the frozen candidate ({now[:12]} != {rec['source_sha256'][:12]})")
        return 0 if now == rec["source_sha256"] else 1
    if subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "--", "src"], capture_output=True, text=True).stdout.strip():
        raise SystemExit("src/ has uncommitted changes")
    summary = json.loads((ROOT / "results" / "v11" / "correction_final" / "summary.json").read_text(encoding="utf-8"))
    cand = summary["candidate"]
    if cand["source_sha256"] != source_digest():
        raise SystemExit("the final verification summary was made for another source than the current one")
    rec = {"frozen_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "source_sha256": cand["source_sha256"], "verifier_sha256": sha("src/pbti/verifier.py"),
           "durable_sha256": sha("src/pbti/v11/durable.py"), "trace_harness_sha256": sha("src/pbti/v11/trace_harness.py"),
           "oracle_sha256": sha("research/V11/oracle/spec_oracle_v3.py"),
           "git_commit_of_the_source": subprocess.run(["git", "-C", str(ROOT), "log", "-1", "--format=%H", "--", "src"],
                                                      capture_output=True, text=True).stdout.strip(),
           "verification": "results/v11/correction_final/summary.json",
           "amendment": "research/V11/AMENDMENT_06.md",
           "note": "The final performance measurements (Amendment 05) are taken on this source; the runner refuses to start otherwise."}
    REC.write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(rec, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
