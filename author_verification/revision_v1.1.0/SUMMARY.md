# PBTI release v1.1.0: author-executed reproduction (2026-12-21), summary

**What this is:** an author-executed, automated computational reproduction of the published release v1.1.0.
- **Executor:** Rajneesh Shukla (lead author), on the author's own machine.
- **Workflow:** the release's own one-command workflow, `experiments/v11/reproduce_principal.sh`, started from a fresh
  anonymous clone of the published tag.
- **What it is not:**
  - **not independent validation:** the workflow and the wrapper script were written with AI assistance, the expected
    values are the stored results, and the executor is an author;
  - **not a full experimental re-execution:** it re-runs a slice of one campaign and three deterministic experiments;
  - **no performance re-measurement:** the throughput ratio is recomputed from the stored measurements.

| Item | Value |
|---|---|
| Release | tag `v1.1.0` (annotated, tag object `c232304a1c28c2e7c64cb2cf52b07a6cfbbd401b`), commit `00e04ff61d7f6e4ad32495be0d4da81f25774140`, tree `95c89ba045a95c43ffc98d95376c06888a188b01`, 1,377 files: https://github.com/rajneeshshukla-stack/provenance-trust-iiot-pipeline/releases/tag/v1.1.0 |
| Run | 2026-12-21T05:57:05Z to 2026-12-21T06:10:37Z (UTC); overall **PASS** |
| Machine | Ubuntu 26.04.1 LTS under Windows Subsystem for Linux 2 (kernel 6.18.58.1-microsoft-standard-WSL2), 8 logical CPUs, 7,833 MB memory; ldd (Ubuntu GLIBC 2.43-2ubuntu2.8) 2.43 |
| Software | Python 3.14.4 (virtual environment: Python 3.14.4; pip 25.1.1); git version 2.53.0 |
| Dependencies | installed from `deploy/requirements.lock.txt` with `--require-hashes --no-deps --only-binary=:all:` from PyPI; `pip check`: no broken requirements; 23 of 23 installed versions equal the lock (`lock_vs_installed.txt`, `pip_freeze.txt`) |

## Results (`RESULT.json`)
| Check | Expected | Observed | Result |
|---|---|---|---|
| frozen pre-registration files unchanged | no changed file | {"research/V4/PREREGISTRATION_V4.sha256": [], "research/V4/PREREGISTRATION_V4_AMENDMENT_1.sha256": []} | **PASS** |
| test suite | 251 passed, 1 skipped | 251 passed, 1 skipped in 304.40s (0:05:04) | **PASS** |
| fresh-seed slice vs stored rows | compared 48 rows, different 0, missing in stored 0 | compared 48 rows, different 0, missing in stored 0 | **PASS** |
| release-authorization traces | 40/40 as expected | 40/40 | **PASS** |
| identity controls | 20/20 as expected | 20/20 | **PASS** |
| crash recovery | 16 in every summary field | {"evidence_is_reference_prefix": 16, "state_matches_reference_prefix": 16, "committed_multiple_of_group": 16, "audit_pass": 16, "after_redelivery_matches_reference": 16, "redelivered_committed_change_nothing": 16, "crashed": 16, "durable_cases": 16} | **PASS** |
| statistics and main tables regenerated | identical to the stored ones | summary files and main tables identical to the stored ones | **PASS** |
| six abstract numbers | {"main_scenarios": 15, "forged_identical": 15, "genuine_loss_identical": 14, "extra_withheld_s": 6.4, "mixed_exposure_cut_pct": 51, "throughput_ratio": 0.19} | {"main_scenarios": 15, "forged_identical": 15, "genuine_loss_identical": 14, "extra_withheld_s": 6.4, "mixed_exposure_cut_pct": 51, "throughput_ratio": 0.19} | **PASS** |

**Regenerated outputs:** the files in `out/summary/` (16) and `out/tables/` (13) are byte-identical to
`results/v11/summary/` and `results/v11/tables/` of the release.

**What the run confirms:**
- 251 tests passed, 1 skipped;
- 48 of 48 fresh-seed rows identical to the stored rows;
- 40 of 40 release-authorization traces, 20 of 20 identity controls, 16 of 16 crash-recovery cases;
- all six abstract numbers reproduced: 15, 15, 14, 6.4 s, 51 % and 0.19.

**The published repository was not changed by the run.** The run had anonymous read access only and used no
credential. Its clone was unchanged after the workflow (stage 7). The tag and the release branch still name commit
`00e04ff`.

## Stages (`stages.tsv`)
| Stage | Result | Duration | Finished (UTC) |
|---|---|---|---|
| 0-preflight | PASS | 0s | 2026-12-21T05:57:13Z |
| 1-download | PASS | 4s | 2026-12-21T05:57:17Z |
| 2-identity | PASS | 0s | 2026-12-21T05:57:17Z |
| 3-checksums | PASS | 1s | 2026-12-21T05:57:18Z |
| 4-environment | PASS | 22s | 2026-12-21T05:57:40Z |
| 5-workflow | PASS | 776s | 2026-12-21T06:10:36Z |
| 6-assessment | PASS | 0s | 2026-12-21T06:10:36Z |
| 7-clean-tree | PASS | 0s | 2026-12-21T06:10:37Z |

## Earlier attempt (retained privately, not published)
- **When:** an attempt started at 2026-12-21T05:54:40Z.
- **What happened:** it stopped in stage 1 (download), before anything was downloaded, installed or executed. GitHub's
  anonymous reference lookup answered with a request for credentials ("could not read Username for
  'https://github.com': terminal prompts disabled", git exit 128).
- **What it was not:** an experimental or computational failure. The records do not show why GitHub asked for
  credentials.
- **Outcome:** the identical script succeeded two and a half minutes later. The attempt's records are kept unchanged
  by the authors.

## How to reproduce
From a Linux or WSL shell, with Python 3.12 or newer (3.14.4 was used):
```bash
git clone --branch v1.1.0 https://github.com/rajneeshshukla-stack/provenance-trust-iiot-pipeline.git pbti && cd pbti
sha256sum -c SHA256SUMS.release --quiet
python3 -m venv ../venv && . ../venv/bin/activate
pip install --require-hashes --no-deps --only-binary=:all: -r deploy/requirements.lock.txt
TMPDIR=$PWD/../out/tmp; mkdir -p "$TMPDIR"; export TMPDIR
bash experiments/v11/reproduce_principal.sh ../out
```
`author_reproduce_v1.1.0.sh` in this folder is the wrapper that was run. It adds the preflight, the identity and
checksum checks, logging and the comparison with the expected results.

## Files
| File | Content |
|---|---|
| `SUMMARY.md` | this summary |
| `RESULT.json` | every check, expected and observed |
| `reproduction.log` | complete terminal log (sanitized, see below) |
| `stages.tsv` | stage results and durations |
| `environment.txt` | operating system, kernel, C library, CPUs, memory, Python, pip, git, executor |
| `remote_refs.txt` | the published tag and commit read from GitHub before cloning |
| `pip_freeze.txt`, `pip_check.txt`, `lock_vs_installed.txt`, `pip_install.log` | dependency records (`pip_install.log` is empty: quiet installation, no message) |
| `out/` | all workflow outputs: frozen-file check, test summary, the 48 re-executed rows and their manifest, row comparison, deterministic results, regenerated statistics (`summary/`) and tables (`tables/`), abstract numbers, logs |
| `evidence_20261221T055705Z_public.tar.gz` | the same run evidence as one archive |
| `author_reproduce_v1.1.0.sh` | the wrapper script that was run (two path lines redacted, see below) |
| `SHA256SUMS` | SHA-256 of every file in this folder |

## Sanitization
Personal file-system paths were replaced. No other byte was changed: for every file, reversing the substitutions
gives the original back, and the JSON files parse to the same content apart from the path.
| File | Occurrences | Substitution |
|---|---|---|
| `out/E11-01-min.manifest.json` | 1 | personal home folder (`/home/<account>/`) → `/home/user/` |
| `out/run.log` | 1 | personal home folder (`/home/<account>/`) → `/home/user/` |
| `reproduction.log` | 3 | personal home folder (`/home/<account>/`) → `/home/user/` |
| `author_reproduce_v1.1.0.sh` | 1 | private Windows evidence path → `/mnt/c/<private workspace>/05_Raw_Results/PA_author_repro_v1.1.0` |
| `author_reproduce_v1.1.0.sh` | 1 | private workspace name in a comment → `<private workspace>/05_Raw_Results/PA_author_repro_v1.1.0/<UTC time>/  on the Windows side.` |

**The unsanitized originals are kept privately.** Their SHA-256 values:
- run archive `evidence_20261221T055705Z.tar.gz`: `0b36686826b7e9f47d143e4b25d0fa5e8be7b2877c8eaf2f3e795a334c3d4e98`;
- `reproduction.log`: `9e519601242444f2d2a361312a46d2fb15f5dc19871b3d769fdcb0ce223d3085`;
- `RESULT.json`: `e2b0c193b900f5b9d7bceba63b4dd3c4b98ec701825511f26d42768064036108`, identical to the public copy;
- wrapper script: `20d003f04ebc42461f62a193b508e24f48035dd286b528c90df99c738f443c1e`.

Earlier records of the submitted study, from the author's run of 7 November 2026, are in `author_verification/`, one
level up. They are unchanged.
