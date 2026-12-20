# Reproduction instructions (revision package, implementation version 1.1)

All commands run from the repository root (Linux or WSL). Nothing needs network access except package installation and
the optional SKAB clone.

## 0. Environment

| Results | Machine | Python |
|---|---|---|
| submitted study (`results/raw/`, `v4/`, `v7/`, `v9/`) | two-vCPU Linux VM, Intel Xeon 2.1 GHz, 7.8 GB | 3.13.18 |
| revision (`results/v11/`), simulations | laptop, Intel i5-10310U, 16 GB, WSL2 | 3.14.4 |
| revision, performance (`results/v11/perf_ec2/`) | one Amazon EC2 m7i.2xlarge instance (Intel Xeon Platinum 8488C, 8 vCPUs, 32 GiB, Ubuntu 26.04; gp3 volume) | 3.14.4 |

Package versions are pinned in `requirements.txt` and, with hashes, in `deploy/requirements.lock.txt` (cryptography
50.0.1, numpy 2.5.3, scipy 1.18.1, pandas 3.0.5, matplotlib 3.11.2, PyYAML 6.0.3, psutil 7.2.2, paho-mqtt 2.1.0, pytest
9.1.1). Every campaign manifest records the interpreter, platform, packages and the SHA-256 digest of `src/`. Simulation
outcomes are deterministic per specification; only timing fields (`_us`, `_ns`, `wall_s`, audit timings) vary.

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install --require-hashes --no-deps -r deploy/requirements.lock.txt
```

## 1. Tests and registered files

```sh
python3 -m pytest -q tests
python3 scripts/verify_prereg_hashes.py
```

The second command checks every file of the registered lists. `src/pbti/verifier.py` differs from its registered hash by
the documented correction only (`research/CORRECTIONS.json`); the registered file is `evaluated_implementation/verifier.py`.

## 2. Principal findings of the revision (about 15-30 minutes, 4 cores)

```sh
bash experiments/v11/reproduce_principal.sh out/
```

Put `out/` on a disk file system: the crash-recovery step refuses RAM-backed temporary directories (such as a `tmpfs`
`/tmp`), and the script uses `out/tmp` unless `TMPDIR` is set.

## 3. Campaigns

Stored campaign rows were produced with version 1. Version 1.1 behaves identically on them (`results/v11/correction/`:
determination, instrumented sample and counts). To run version 1 exactly, copy `evaluated_implementation/verifier.py`
over `src/pbti/verifier.py` in a scratch copy.

```sh
python3 experiments/run_v4.py experiments/v4_configs/A1_review.json --out /tmp/A1_review.jsonl   # submitted study
experiments/v9/run_all_b5c.sh [SKAB_DIR]                      # corrected feed-level comparator, about 5 h on 2 vCPUs
python3 experiments/v11/run_v11.py experiments/v11/configs/E11-01.json --out /tmp/E11-01.jsonl --workers 4 --fastcanon
```

Always write to a new output file, so that the stored results are kept. The stage-to-file map is in supplement Tables S7
and S10; `research/V3/REPRODUCTION_GUIDE.md` gives the commands of the submitted study.

## 4. SKAB dataset (third-party input, GPL-3.0, not redistributed)

```sh
git clone https://github.com/waico/SKAB SKAB && git -C SKAB checkout b2c0d46c2971dcbfe71e26087b6d231998bb91c2
python3 -I tools/v9/check_skab.py SKAB            # per-file SHA-256 against results/raw/v3_replay_skab_dataset.json
```

## 5. Attacker-model campaign and checks (submitted study)

```sh
python3 experiments/v9/run_attacker_consistent.py --out /tmp/attacker.jsonl
python3 experiments/v9/attacker_controls.py
tools/v9/b5c_refmodel_campaign.sh /tmp/b5c_refmodel validation
```

## 6. Analysis, tables and figures

```sh
tools/v9/build_corrected_results.sh OUT_DIR            # submitted study: analysis, figures and generated tables
tools/v9/regenerate_analysis.sh TREE                   # the analysis scripts alone, on any copy of the repository
python3 analysis/v11/analyze_v11.py results/v11/raw OUT_DIR            # revision statistics
python3 analysis/v11/make_main_tables.py OUT_DIR \
    --complexity results/v11/perf_ec2/full-20261219T035122Z/candidate/E11-07_complexity.json \
    --host-phrase "one Amazon EC2 m7i.2xlarge instance"              # revision tables (Table S48 from environment B)
python3 analysis/v11/make_perf_tables.py OUT_DIR --perf results/v11/perf_ec2/full-20261219T035122Z/candidate/perf_disk \
    --host HOST_RECORDS --sync results/v11/host_evidence_evaluated/E11-11m_sync_calls.jsonl \
    --linux-worker --host-phrase "one Amazon EC2 m7i.2xlarge instance"   # performance tables (environment B)
```

The performance tables also read the per-run host monitor records of the EC2 instance (`HOST_RECORDS`: memory, paging
and process provenance), which the screening columns and paging exclusions use. Those records contain the cloud
account and instance identifiers and are kept by the authors, not in this package. Without them the script stops; the
measured values themselves are in `results/v11/perf_ec2/full-20261219T035122Z/` (`summary.json` and the per-run files).
Without `--complexity`, `make_main_tables.py` tabulates the superseded laptop measurement
(`results/v11/SUPERSEDED_ENVIRONMENT_A.md`).

The article sources of the earlier manuscript draft are not part of this package, nor are the export, compile-stub and
page-layout tools that served only that draft.

## 7. Performance measurements

`experiments/v11/perf_*.py` under `experiments/v11/guarded_run.py`, configurations and rules in `research/V11/` (amendments
01-06). They need an idle machine, a disk-backed `TMPDIR` and, for the messaging runs, Mosquitto. The reported values
are measurements of one Amazon EC2 m7i.2xlarge instance (environment B; supplement Section S12): `results/v11/perf_ec2/full-20261219T035122Z/`
(`candidate/`, version 1.1, reported; `evaluated/`, version 1, same boot). Expect different numbers elsewhere; ratios within
one campaign are the robust quantities. The laptop measurements (`perf_disk/`, `perf_disk_evaluated/` and related folders)
are superseded and kept as records (`results/v11/SUPERSEDED_ENVIRONMENT_A.md`).

## 8. The correction of version 1.1

```sh
python3 experiments/v11/aud12_minimal.py out/minimal.json          # the four cases of supplement Table S67
python3 experiments/v11/aud12_exhaustive.py out/exhaustive.json    # 2,304 single-statement traces
python3 experiments/v11/differential_oracle.py --n 20000 --workers 4 --extended --out out/diff.json
PBTI_ORACLE=research/V11/oracle/spec_oracle.py python3 experiments/v11/differential_oracle.py --n 20000 --workers 4 \
    --extended --out out/diff_v1_spec.json                         # against the version 1 specification
python3 experiments/v11/recovery_probe.py out/recovery_probe.json   # the two gaps found by the audit: before the corrections they
                                                                   # show (tag v11-candidate-aud12, in the authors' research repository), now recovery stops / the decision is refused
python3 experiments/v11/recovery_cases.py out/recovery_cases.json   # crash recovery with reviewed releases under every policy (24 cases)
python3 -m pytest -q tests/v11/test_recovery.py tests/v11/test_reviewer_validity.py
python3 experiments/v11/differential_oracle.py --n 20000 --workers 4 --extended --out out/diff_final.json   # oracle v3: also varies the reviewer window
```

Historical tools. `src/pbti/v11/key_order.py` and `experiments/v11/key_order_check.py` rebuilt the evaluated verifier with
only the check block reordered, to produce `results/v11/AUD-12_key_order.json` before the correction was adopted. They
need the evaluated source text and cannot run on version 1.1, so they are kept in the authors' research repository only
and are not part of the publication copy; their output file stays.

## Units of memory fields (legacy labels)

Memory is measured in binary units. Some field names, column headers and table labels written by the analysis code keep
legacy decimal-looking labels:
- field names ending in `_mb` (for example `rss_main_mb`, `rss_workers_mb`, `rss_delta_mb`, `verifier_rss_peak_mb`,
  `peak_rss_mb`, `rss_mb`, `db_mb`) are MiB: bytes / 2^20, or `ru_maxrss` / 1024 on Linux;
- `ram_gb` is GiB: `psutil.virtual_memory().total` / 2^30;
- the "RSS MB" header written by `analysis/analyze_v3.py` (`manuscript/generated/tabS_e2e_skab.tex`) and the "MB" label in
  `tools/v9/build_data_s1.py` are MiB.

The code is kept unchanged so that it stays identical to the reproduced version. The article and supplement print these
values with binary units (KiB, MiB, GiB).

## 9. What has and has not been reproduced

All runs, re-executions and checks in this package were made with AI assistance by the process that produced the
results, except one re-execution of the submitted package's kit by an author (`author_verification/`). Beyond that
re-execution, the only human verification is the authors' reviews and a co-author's retrospective assessment of three
representative verification exercises (supplement Sections S3, S13 and S14). There is no independent or external
reproduction.
