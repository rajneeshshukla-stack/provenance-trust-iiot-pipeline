#!/usr/bin/env bash
# Author-executed reproduction of the PUBLISHED PBTI release v1.1.0, in WSL (Linux).
#
#   bash author_reproduce_v1.1.0.sh            (from a WSL terminal; about 15-30 minutes)
#
# What it does, fail-closed, everything logged:
#   0 preflight   tools, Python (3.14.4 documented; >= 3.12 required), venv support, disk space, file system
#   1 download    anonymous clone of tag v1.1.0 from GitHub (no credential: every credential helper is disabled)
#   2 identity    annotated tag object, commit 00e04ff, tree 95c89ba, 1,377 files, single commit
#   3 checksums   every line of SHA256SUMS.release
#   4 environment new virtual environment from the hash-locked file deploy/requirements.lock.txt
#                 (--require-hashes, --no-deps, --only-binary=:all:, PyPI only, user pip config ignored); pip check;
#                 installed versions = the 23 locked versions
#   5 workflow    the release's own experiments/v11/reproduce_principal.sh (unchanged)
#   6 assessment  outputs compared with the expected results (251 passed/1 skipped; 48/48 rows; 40/40; 20/20; 16/16;
#                 summary and tables identical; six abstract numbers)
#   7 clean tree  the clone is unchanged after the run
# Evidence: everything stays in ~/pbti_author_repro/v1.1.0_<UTC time>/ (read-only at the end) and a copy of the
# evidence (log, results, archive, checksums) goes to
#   <private workspace>/05_Raw_Results/PA_author_repro_v1.1.0/<UTC time>/  on the Windows side.
# It changes nothing on GitHub or in the research workspace, uses no credential, and runs no experiment campaign
# beyond the workflow's slice. Performance is not re-measured (the workflow recomputes only the reported ratio).
set -Eeuo pipefail
umask 022

REPO_URL="https://github.com/rajneeshshukla-stack/provenance-trust-iiot-pipeline.git"
TAG="v1.1.0"
EXP_COMMIT="00e04ff61d7f6e4ad32495be0d4da81f25774140"
EXP_TREE="95c89ba045a95c43ffc98d95376c06888a188b01"
EXP_TAG_OBJECT="c232304a1c28c2e7c64cb2cf52b07a6cfbbd401b"
EXP_FILES=1377
WIN_EVIDENCE="/mnt/c/<private workspace>/05_Raw_Results/PA_author_repro_v1.1.0"

TS=$(date -u +%Y%m%dT%H%M%SZ)
BASE="${PBTI_REPRO_BASE:-$HOME/pbti_author_repro}/v1.1.0_$TS"
REPO="$BASE/repo"; VENV="$BASE/venv"; OUT="$BASE/out"; LOG="$BASE/reproduction.log"; STAGES="$BASE/stages.tsv"
mkdir -p "$BASE"
exec > >(tee -a "$LOG") 2>&1
CURRENT="setup"; OVERALL="FAIL"

# git: anonymous and prompt-free; ignore any credential helper (e.g. the Windows Git Credential Manager from WSL)
export GIT_TERMINAL_PROMPT=0 GCM_INTERACTIVE=Never
G() { git -c credential.helper= -c core.autocrlf=false -c advice.detachedHead=false "$@"; }
# pip: PyPI only; no user or global pip configuration; no cache; no self-update check
export PIP_CONFIG_FILE=/dev/null PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 PIP_NO_INPUT=1
unset PIP_INDEX_URL PIP_EXTRA_INDEX_URL PYTHONPATH PYTHONHOME PYTHONSTARTUP VIRTUAL_ENV || true

now() { date -u +%Y-%m-%dT%H:%M:%SZ; }
stage() {   # stage NAME: header and timing record
  CURRENT="$1"; STAGE_T0=$(date +%s)
  printf '\n===== %s  stage %s\n' "$(now)" "$1"
}
stage_ok() { printf '%s\t%s\tPASS\t%ss\n' "$(now)" "$CURRENT" "$(( $(date +%s) - STAGE_T0 ))" >> "$STAGES"; echo "PASS  $CURRENT"; }
die() { echo "STOP  $CURRENT: $*"; exit 1; }

finalize() {
  local code=$?
  set +e
  [ "$OVERALL" = "PASS" ] || printf '%s\t%s\tFAIL\texit %s\n' "$(now)" "$CURRENT" "$code" >> "$STAGES"
  printf '\n===== %s  finalize (overall %s, last stage %s, exit %s)\n' "$(now)" "$OVERALL" "$CURRENT" "$code"
  {
    echo "executed_by: ${EXECUTED_BY:-not stated}"
    echo "run_started_utc: $TS"; echo "finished_utc: $(now)"; echo "overall: $OVERALL"; echo "last_stage: $CURRENT"
    echo "wsl_kernel: $(uname -r)"; echo "os: $(. /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-unknown}")"
    echo "glibc: $(ldd --version 2>/dev/null | head -1)"; echo "cpus: $(nproc)"; echo "memory: $(free -m | sed -n 2p)"
    echo "python_system: $(python3 --version 2>&1)"; echo "git: $(git --version)"
    [ -x "$VENV/bin/python" ] && echo "python_venv: $("$VENV/bin/python" --version 2>&1); pip $("$VENV/bin/python" -m pip --version 2>/dev/null | cut -d' ' -f2)"
  } > "$BASE/environment.txt"
  [ -f "$BASE/RESULT.json" ] || printf '{"release": "%s", "commit": "%s", "executed_by": "%s", "overall": "FAIL", "failed_stage": "%s", "exit": %s}\n' \
      "$TAG" "$EXP_COMMIT" "${EXECUTED_BY:-not stated}" "$CURRENT" "$code" > "$BASE/RESULT.json"
  # evidence archive: everything except the virtual environment, the clone and the temporary crash databases
  tar -C "$BASE" --exclude='./venv' --exclude='./repo' --exclude='./out/tmp' -czf "$BASE/evidence_$TS.tar.gz" . 2>/dev/null
  ( cd "$BASE" && sha256sum reproduction.log stages.tsv environment.txt RESULT.json evidence_$TS.tar.gz 2>/dev/null > SHA256SUMS.evidence )
  if [ -d "$(dirname "$WIN_EVIDENCE")" ]; then
    mkdir -p "$WIN_EVIDENCE/$TS" && cp "$BASE"/{reproduction.log,stages.tsv,environment.txt,SHA256SUMS.evidence,evidence_$TS.tar.gz} "$WIN_EVIDENCE/$TS/" 2>/dev/null
    cp "$BASE/RESULT.json" "$WIN_EVIDENCE/$TS/"
    echo "evidence copied to: $WIN_EVIDENCE/$TS"
  else
    echo "Windows workspace not reachable; evidence only in $BASE"
  fi
  chmod -R a-w "$BASE/out" "$BASE"/*.txt "$BASE"/*.tsv "$BASE"/*.json "$BASE"/*.gz "$BASE"/SHA256SUMS.evidence 2>/dev/null
  echo "evidence (read-only): $BASE"
  if [ "$OVERALL" = "PASS" ]; then echo "RESULT: PASS - the published release v1.1.0 reproduced its stored outputs."
  else echo "RESULT: FAIL at stage $CURRENT (exit $code). Nothing was changed; send the evidence folder name to Claude Code."; fi
}
trap finalize EXIT

echo "PBTI v1.1.0 author-executed reproduction; evidence folder $BASE; started $(now)"
if [ -z "${EXECUTED_BY:-}" ] && [ -t 0 ]; then read -r -p "Your name (recorded as the person who executed this run): " EXECUTED_BY; fi
echo "executed by: ${EXECUTED_BY:-not stated}"

# ---------------------------------------------------------------------------------------------------------------- 0
stage "0-preflight"
for t in git python3 sha256sum tar; do command -v "$t" >/dev/null || die "missing tool: $t"; done
PYV=$(python3 -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])')
python3 -c 'import sys; sys.exit(0 if sys.version_info[:2] >= (3, 12) else 1)' || die "Python $PYV: 3.12 or newer is required (3.14.4 documented)"
[ "$PYV" = "3.14.4" ] && echo "Python $PYV (the documented revision version)" || echo "NOTE: Python $PYV; the revision results were produced with 3.14.4 (recorded, not an error)"
python3 -c 'import venv, ensurepip' 2>/dev/null || die "Python venv support missing: sudo apt install python3-venv (or python${PYV%.*}-venv)"
FSTYPE=$(stat -f -c %T "$BASE"); echo "evidence file system: $FSTYPE"
case "$FSTYPE" in tmpfs|ramfs) die "the evidence folder is on a RAM file system; set PBTI_REPRO_BASE to a disk folder";; esac
case "$BASE" in /mnt/*) die "run on the Linux file system (e.g. ~/), not under /mnt";; esac
FREE_GB=$(( $(df -Pk "$BASE" | awk 'NR==2{print $4}') / 1048576 )); echo "free disk: ${FREE_GB} GB"
[ "$FREE_GB" -ge 5 ] || die "at least 5 GB free disk space needed"
echo "cpus $(nproc); $(free -m | sed -n 2p | awk '{print "memory " $2 " MB"}')"
for u in https://pypi.org/simple/numpy/ https://github.com; do
  python3 -c 'import sys, urllib.request; urllib.request.urlopen(urllib.request.Request(sys.argv[1], headers={"User-Agent": "pbti-repro"}), timeout=30)' "$u" \
    || die "not reachable: $u"
done
stage_ok

# ---------------------------------------------------------------------------------------------------------------- 1
stage "1-download"
REMOTE=$(G ls-remote "$REPO_URL" "refs/tags/$TAG" "refs/tags/$TAG^{}")
echo "$REMOTE" | tee "$BASE/remote_refs.txt"
grep -q "^$EXP_TAG_OBJECT[[:space:]]refs/tags/$TAG$" <<<"$REMOTE" || die "published tag object is not $EXP_TAG_OBJECT"
grep -q "^$EXP_COMMIT[[:space:]]refs/tags/$TAG^{}$" <<<"$REMOTE" || die "published tag does not point to $EXP_COMMIT"
G clone -q --branch "$TAG" --single-branch "$REPO_URL" "$REPO"
stage_ok

# ---------------------------------------------------------------------------------------------------------------- 2
stage "2-identity"
cd "$REPO"
[ "$(git rev-parse HEAD)" = "$EXP_COMMIT" ] || die "commit $(git rev-parse HEAD) is not $EXP_COMMIT"
[ "$(git rev-parse 'HEAD^{tree}')" = "$EXP_TREE" ] || die "tree is not $EXP_TREE"
[ "$(git rev-parse "refs/tags/$TAG")" = "$EXP_TAG_OBJECT" ] && [ "$(git cat-file -t "refs/tags/$TAG")" = "tag" ] || die "tag $TAG is not the published annotated tag"
[ "$(git ls-files | wc -l)" -eq "$EXP_FILES" ] || die "file count is not $EXP_FILES"
[ "$(git rev-list --count HEAD)" -eq 1 ] || die "the release must be a single commit"
git cat-file -p "refs/tags/$TAG" | sed -n '1,4p'
echo "commit $EXP_COMMIT, tree $EXP_TREE, $EXP_FILES files, single commit"
stage_ok

# ---------------------------------------------------------------------------------------------------------------- 3
stage "3-checksums"
sha256sum -c SHA256SUMS.release --quiet || die "SHA256SUMS.release does not verify"
echo "SHA256SUMS.release: $(wc -l < SHA256SUMS.release) lines, all OK"
stage_ok

# ---------------------------------------------------------------------------------------------------------------- 4
stage "4-environment"
python3 -m venv "$VENV"
"$VENV/bin/python" -m pip --version
"$VENV/bin/python" -m pip install -q --require-hashes --no-deps --only-binary=:all: \
    --index-url https://pypi.org/simple -r deploy/requirements.lock.txt > "$BASE/pip_install.log" 2>&1 \
    || { tail -20 "$BASE/pip_install.log"; die "hash-locked installation failed (see pip_install.log)"; }
"$VENV/bin/python" -m pip freeze --all > "$BASE/pip_freeze.txt"
"$VENV/bin/python" -m pip check | tee "$BASE/pip_check.txt"
"$VENV/bin/python" - "$BASE/pip_freeze.txt" deploy/requirements.lock.txt <<'PYEOF' | tee "$BASE/lock_vs_installed.txt"
import re, sys
norm = lambda n: re.sub(r"[-_.]+", "-", n).lower()
inst = {norm(a): b for a, b in (l.strip().split("==", 1) for l in open(sys.argv[1]) if "==" in l)}
lock = {norm(a): b for a, b in re.findall(r"^([A-Za-z0-9_.-]+)==(\S+)", open(sys.argv[2]).read(), re.M)}
bad = {k: (v, inst.get(k)) for k, v in lock.items() if inst.get(k) != v}
print(f"locked {len(lock)}; installed at the locked version {len(lock) - len(bad)}" + (f"; DIFFERENT {bad}" if bad else ""))
sys.exit(1 if bad or len(lock) != 23 else 0)
PYEOF
stage_ok

# ---------------------------------------------------------------------------------------------------------------- 5
stage "5-workflow"
export TMPDIR="$OUT/tmp" SQLITE_TMPDIR="$OUT/tmp"; mkdir -p "$TMPDIR"
W0=$(date +%s)
PATH="$VENV/bin:$PATH" PY="$VENV/bin/python" bash experiments/v11/reproduce_principal.sh "$OUT"
echo "reproduce_principal.sh: exit 0 in $(( $(date +%s) - W0 )) s"
stage_ok

# ---------------------------------------------------------------------------------------------------------------- 6
stage "6-assessment"
"$VENV/bin/python" - "$OUT" "$BASE/RESULT.json" "$EXP_COMMIT" "$TAG" "${EXECUTED_BY:-not stated}" <<'PYEOF'
import json, re, sys
from pathlib import Path
out, dest, commit, tag, who = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5]
rd = lambda n: (out / n).read_text(encoding="utf-8")
js = lambda n: json.loads(rd(n))
checks = []
def chk(name, expected, observed, ok):
    checks.append({"check": name, "expected": expected, "observed": observed, "pass": bool(ok)})
    print(("PASS " if ok else "FAIL ") + f"{name}: observed {observed} (expected {expected})")
pre = js("prereg_hashes.json")
chk("frozen pre-registration files unchanged", "no changed file", {k: v["changed"] for k, v in pre.items()},
    all(not v["changed"] for v in pre.values()))
py = rd("pytest.txt").strip()
chk("test suite", "251 passed, 1 skipped", py, re.match(r"^251 passed, 1 skipped\b", py))
cmp_ = rd("compare.txt").strip()
chk("fresh-seed slice vs stored rows", "compared 48 rows, different 0, missing in stored 0", cmp_,
    cmp_ == "compared 48 rows, different 0, missing in stored 0")
for f, n, label in (("release_traces.json", 40, "release-authorization traces"), ("identity_controls.json", 20, "identity controls")):
    d = js(f); ok_n = sum(c["as_expected"] for c in d["cases"])
    chk(label, f"{n}/{n} as expected", f"{ok_n}/{len(d['cases'])}", len(d["cases"]) == n and ok_n == n)
cr = js("crash_recovery.json")["summary"]
chk("crash recovery", "16 in every summary field", cr, len(cr) == 8 and all(v == 16 for v in cr.values()))
rg = rd("regeneration.txt").strip()
chk("statistics and main tables regenerated", "identical to the stored ones", rg, rg == "summary files and main tables identical to the stored ones")
pn = js("principal_numbers.json")
lines = [l for l in rd("principal_numbers.txt").splitlines() if l.strip()]
obs = {"main_scenarios": pn["main_scenarios"]["scenarios"], "forged_identical": pn["main_scenarios"]["final_forged_identical"],
       "genuine_loss_identical": pn["main_scenarios"]["final_genuine_loss_identical"],
       "extra_withheld_s": round(pn["review_schedule"]["e5_extra_withheld_s"], 1),
       "mixed_exposure_cut_pct": round(pn["review_schedule"]["mixed_exposure_cut_pct"]),
       "throughput_ratio": round(pn["closed_loop"]["ratio"], 2)}
exp = {"main_scenarios": 15, "forged_identical": 15, "genuine_loss_identical": 14, "extra_withheld_s": 6.4,
       "mixed_exposure_cut_pct": 51, "throughput_ratio": 0.19}
chk("six abstract numbers", exp, obs, obs == exp and pn.get("all_reproduced") is True and len(lines) == 6
    and all(l.startswith("OK") for l in lines))
ok = all(c["pass"] for c in checks)
dest.write_text(json.dumps({"release": tag, "commit": commit, "executed_by": who, "kind": "author-executed re-execution of "
    "the published release on the same code (not independent validation)", "overall": "PASS" if ok else "FAIL",
    "checks": checks}, indent=1) + "\n", encoding="utf-8")
sys.exit(0 if ok else 1)
PYEOF
stage_ok

# ---------------------------------------------------------------------------------------------------------------- 7
stage "7-clean-tree"
CHANGED=$(git status --porcelain)
[ -z "$CHANGED" ] || { echo "$CHANGED"; die "the clone changed during the run"; }
echo "clone unchanged"
stage_ok
OVERALL="PASS"
