#!/usr/bin/env bash
# Minimal reproduction of the principal findings (about 30 min on a 4-core laptop).
#   python3 -m venv .venv && . .venv/bin/activate && pip install --require-hashes --no-deps -r deploy/requirements.lock.txt
#   bash experiments/v11/reproduce_principal.sh OUT_DIR
# Steps 3-5 re-execute a slice of the fresh-seed campaign and three deterministic experiments; step 6 regenerates the
# fresh-seed statistics and main tables from the stored per-run rows; step 7 recomputes the abstract's numbers from the
# stored rows.  Performance values are wall-clock measurements: only their summary ratio is recomputed, not re-measured.
# Re-execution on the same code shows that the package reproduces its stored outputs; it is not independent validation
# of the method.
set -euo pipefail
cd "$(dirname "$0")/../.."
OUT=${1:?usage: reproduce_principal.sh OUT_DIR}
mkdir -p "$OUT"
# The crash-recovery step refuses RAM-backed temporary directories (experiments/v11/env_preflight.py): unless TMPDIR is set,
# use a folder under OUT_DIR, which must then be on a disk file system.
if [ -z "${TMPDIR:-}" ]; then export TMPDIR="$(cd "$OUT" && pwd)/tmp"; mkdir -p "$TMPDIR"; fi
export SQLITE_TMPDIR="${SQLITE_TMPDIR:-$TMPDIR}"
PY=${PY:-python3}
W=${WORKERS:-4}
echo "== 1/7 frozen files";      sha256sum -c research/V11/PROTOCOL_V11.sha256 --quiet
$PY scripts/verify_prereg_hashes.py > "$OUT/prereg_hashes.json"
echo "== 2/7 tests";             $PY -m pytest -q -p no:cacheprovider tests | tail -1 | tee "$OUT/pytest.txt"
echo "== 3/7 fresh-seed slice (3 seeds, 4 arms, 4 workloads)"
$PY experiments/v11/run_v11.py experiments/v11/configs/E11-01-min.json --out "$OUT/E11-01-min.jsonl" \
    --workers "$W" --fastcanon > "$OUT/run.log"
echo "== 4/7 compare with stored rows"
$PY experiments/v11/compare_rows.py results/v11/raw/E11-01.jsonl "$OUT/E11-01-min.jsonl" | tee "$OUT/compare.txt"
echo "== 5/7 deterministic experiments"
$PY experiments/v11/release_authz_traces.py --out "$OUT/release_traces.json"
$PY experiments/v11/identity_controls.py --out "$OUT/identity_controls.json" | head -1
$PY experiments/v11/crash_recovery.py --out "$OUT/crash_recovery.json" --seeds 3001 | head -1
echo "== 6/7 statistics and main tables from the stored rows"
$PY analysis/v11/analyze_v11.py results/v11/raw "$OUT/summary" > "$OUT/analyze.log"
for f in results/v11/summary/*; do cmp "$f" "$OUT/summary/$(basename "$f")"; done
# Table S48 is a timing measurement: it is tabulated from the reported environment B file (Amendment 08), not re-measured
B=results/v11/perf_ec2/full-20261219T035122Z/candidate
$PY analysis/v11/make_main_tables.py "$OUT/tables" --complexity "$B/E11-07_complexity.json" \
    --host-phrase "one Amazon EC2 m7i.2xlarge instance" > "$OUT/tables.log"
diff -r results/v11/tables "$OUT/tables"
git diff --exit-code --stat results/v11/exploratory
echo "summary files and main tables identical to the stored ones" | tee "$OUT/regeneration.txt"
echo "== 7/7 abstract numbers from the stored rows"
$PY experiments/v11/principal_numbers.py "$OUT/principal_numbers.json" | tee "$OUT/principal_numbers.txt"
echo "== done; outputs in $OUT"
