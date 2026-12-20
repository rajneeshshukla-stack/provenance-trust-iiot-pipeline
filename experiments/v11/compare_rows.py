#!/usr/bin/env python3
"""Field-by-field comparison of re-run V11 rows with stored rows (timing fields excluded).
usage: python3 compare_rows.py STORED.jsonl NEW.jsonl   (exit status 1 on any difference or missing row)"""
import json
import sys

SKIP = ("_us", "wall_s", "audit_static_s", "audit_replay_s")


def load(p):
    return {(r["campaign"].replace("-min", ""), r["scenario"], r["arm"], r["seed"], r["variant"]): r
            for r in map(json.loads, open(p, encoding="utf-8")) if "error" not in r}


def main():
    stored, new = load(sys.argv[1]), load(sys.argv[2])
    missing = [k for k in new if k not in stored]
    diff = []
    for k, r in new.items():
        s = stored.get(k)
        if s is None:
            continue
        names = {f for f in set(r) | set(s) if f != "campaign" and not any(t in f for t in SKIP)}
        bad = sorted(f for f in names if r.get(f) != s.get(f))
        if bad:
            diff.append((k, bad[:5]))
    print(f"compared {len(new) - len(missing)} rows, different {len(diff)}, missing in stored {len(missing)}")
    for d in diff[:10]:
        print("  ", d)
    return 1 if diff or missing or not new else 0


if __name__ == "__main__":
    sys.exit(main())
