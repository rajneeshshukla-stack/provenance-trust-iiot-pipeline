#!/usr/bin/env bash
# E11-11m (AMENDMENT_01): count sync-family system calls of each system's closed-loop run with kernel tracepoints.
# Run as root (tracing needs it); the measured process runs as the unprivileged USER.  Timing is not reported.
# WSL runs the distribution in its own PID namespace, so filtering by PID (set_event_pid) matches nothing: calls are
# counted by process name (python*), with no other Python process allowed to be active, and a positive control that
# makes 3 fsync and 3 fdatasync calls must be counted exactly before anything is measured.
# The tracing settings it changes are runtime only and are restored on exit.
# usage (as root): fsync_count.sh USER REPO OUTFILE TMPDIR [N]
set -eu
U=$1; REPO=$2; OUT=$3; TD=$4; N=${5:-20000}
T=/sys/kernel/tracing
EVENTS="fsync fdatasync msync sync_file_range syncfs"
OLD_ON=$(cat $T/tracing_on)
cleanup() {
  echo 0 > $T/tracing_on
  for e in $EVENTS; do echo 0 > $T/events/syscalls/sys_enter_$e/enable; done
  echo > $T/trace
  echo "$OLD_ON" > $T/tracing_on
}
trap cleanup EXIT
H=$(getent passwd "$U" | cut -d: -f6)
PY="$H/pbti_v11/venv/bin/python"

count() { grep -cE "^ *python[^ ]*-[0-9]+ .*sys_$1\(" $T/trace || true; }
start_trace() {
  echo 0 > $T/tracing_on; echo > $T/trace
  for e in $EVENTS; do echo 1 > $T/events/syscalls/sys_enter_$e/enable; done
  echo 1 > $T/tracing_on
}

if pgrep '^python' > /dev/null; then echo "another python process is running:"; pgrep -a '^python'; exit 3; fi
start_trace
runuser -u "$U" -- "$PY" -c "import os,tempfile; fd,p=tempfile.mkstemp(dir='$TD'); [(os.write(fd,b'x'),os.fsync(fd),os.fdatasync(fd)) for _ in range(3)]; os.remove(p)"
echo 0 > $T/tracing_on
if [ "$(count fsync)" != 3 ] || [ "$(count fdatasync)" != 3 ]; then
  echo "positive control failed: fsync=$(count fsync) fdatasync=$(count fdatasync)"; exit 4
fi
: > "$OUT"
echo "{\"system\": \"positive-control\", \"fsync\": 3, \"fdatasync\": 3}" >> "$OUT"
for S in B1 B2 B3 B4 PBTI PBTI-blobs; do
  start_trace
  RES=$(cd "$REPO" && runuser -u "$U" -- env TMPDIR="$TD" SQLITE_TMPDIR="$TD" PYTHONDONTWRITEBYTECODE=1 \
        "$PY" experiments/v11/fsync_target.py "$S" "$N")
  echo 0 > $T/tracing_on
  LINE="{\"system\": \"$S\""
  for e in $EVENTS; do LINE="$LINE, \"$e\": $(count $e)"; done
  echo "$LINE, \"run\": $RES}" | tee -a "$OUT"
done
