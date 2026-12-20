# PBTI-IIoT — research package (revision, implementation version 1.1)

Reference implementation, baselines, deterministic evaluation testbed, raw results, analysis scripts and verification
tools for the article *"Conflict Containment and Release Policies for Industrial IoT Edge-to-Cloud Data Pipelines:
Measured Security–Availability Trade-offs"* (Rajneesh Shukla and Punit Gupta; revised manuscript for IEEE Access).

**Release v1.1.0** (git tag `v1.1.0` of this repository; no archive DOI). The earlier public version remains on the
`main` branch and in the repository history. The verification in this package was carried out with AI assistance,
apart from the author re-execution and reviews described in supplement Sections S3, S13 and S14; it is not independent
validation and not an independent reproduction.

## Implementation versions

* **Current (`src/`), version 1.1.** A statement whose origin or relay key is not yet valid at receipt is refused before
  revocation is considered, so it can never enter authority through a reviewed release
  (`docs/PROTOCOL_SPECIFICATION.md` 1.1, invariant I11 in `docs/STATE_MACHINE.md`; AUD-12). A review decision is accepted
  only with a reviewer credential that is valid at the decision time (AUD-14, specification section 6). Crash recovery
  after a reviewed release reproduced the uninterrupted run in the evaluated cases (24 cases, one receipt and one review
  each, the crash simulated in the process), given the deployment's release-evidence policy, witness and compromise bounds as arguments (AUD-13,
  section 13). Recovery compares only replayed review decisions with the recorded ones, those settings are not stored with
  the log, a crash inside a review transaction was not tested, and commits survive a process crash but not necessarily a
  power failure (supplement Section S11). The two later corrections follow an audit of the first
  (`research/V11/AMENDMENT_06.md`).
* **Evaluated, version 1.** The submitted and revision campaign results were produced with the version whose
  byte-exact `verifier.py` and specification are in `evaluated_implementation/`. It could
  release into authority a statement received while one of its keys was revoked and one, possibly the same, was not yet
  valid (`research/V11/AMENDMENT_05.md`).
* `research/CORRECTIONS.json` pins both `verifier.py` hashes (the AUD-12-only hash is kept as an intermediate);
  `scripts/verify_prereg_hashes.py` accepts exactly these changes to the preregistered files.
* **What the changes affect.** No campaign run can present a key before its validity start or decide a review with a
  credential outside its validity window, so the campaign results are unchanged: `results/v11/correction/` (AUD-12: every
  cell of every campaign) and `results/v11/correction_final/` (the final candidate: the campaign groups that make review
  decisions, and the targeted verification). **Performance:** both implementations were measured on one Amazon EC2 m7i.2xlarge
  instance, each step's two implementations in the same boot (the MQTT/TLS steps in a second boot; environment B;
  supplement Section S12): the reported version 1.1 values are in
  `results/v11/perf_ec2/full-20261219T035122Z/candidate/`, version 1 in `.../evaluated/`. The earlier laptop measurements
  (environment A) are kept and superseded (`results/v11/SUPERSEDED_ENVIRONMENT_A.md`); no value combines the two.

## Layout

```
02_Supplementary_Materials/  supplementary material of the article (Document S1, PDF), per-run summary data (Data_S1)
                   and 600-dpi figures
src/pbti/          implementation (PBTI verifier, baselines B1-B4, historical B5 b5.py, corrected B5 b5_corrected.py,
                   selective holds, reviewer, testbed sim.py, oracle, temporal tracer, revision variants v11/)
tests/             unit, property, invariant, workflow and regression tests
experiments/       campaign runners (run_campaign.py, run_v4.py, v4_configs/, v9/) and revision runners (v11/)
analysis/          analysis scripts (analyze.py, analyze_v3.py, analyze_v4.py, v11/)
formal/            locality proof, review checklist and audit, ProVerif models, bounded checks
research/          analysis plans with hashes (V3, V4, V11 and amendments), reference oracle, decision logs, literature
docs/              protocol, state machine, threat model, baseline specifications, reproduction instructions
evaluated_implementation/  version 1 verifier and specification (not imported)
results/           raw rows, summaries and verification records; see the folder names above
tools/             audit, re-execution and analysis tools
```

Directory and file names such as `v3_`, `v4/`, `A1_review` and `tools/v7/` are the identifiers under which the stages
were run; recorded hashes and manifests refer to them (supplement Tables S7 and S10 map them).

## Reproduction

Python 3.14.4 was used for the revision's runs and 3.13.18 for the submitted study; package versions are pinned with
hashes in `deploy/requirements.lock.txt` (`requirements.txt` lists them). Linux or WSL.

```sh
git clone --branch v1.1.0 https://github.com/rajneeshshukla-stack/provenance-trust-iiot-pipeline.git pbti && cd pbti
# a git clone is needed: the workflow uses git, so a source archive without .git does not work
python3 -m venv .venv && . .venv/bin/activate
pip install --require-hashes --no-deps -r deploy/requirements.lock.txt
bash experiments/v11/reproduce_principal.sh out/     # about 15-30 min on a 4-core laptop
```

It checks the registered files (with the documented correction), runs the tests, re-executes a fresh-seed slice and
compares it row by row with the stored results, repeats the release and identity experiments and one seed of the
crash-recovery experiment (16 of 48 cases),
regenerates the fresh-seed statistics and main tables from the stored rows and recomputes the abstract's numbers. It is
deterministic re-execution, not independent validation. Further instructions: `docs/REPRODUCTION.md`.

The SKAB dataset used by the replay (GPL-3.0) is not included:
`git clone https://github.com/waico/SKAB && git -C SKAB checkout b2c0d46c2971dcbfe71e26087b6d231998bb91c2`.

Performance measurements (`experiments/v11/perf_*.py`, `guarded_run.py`) need an idle machine, a disk-backed `TMPDIR`
and, for the messaging runs, Mosquitto; see the amendments.

> Scope: PBTI provides verifiable evidence about identity, integrity, authorization, provenance and processing history
> within its threat model. It does **not** establish that a measurement is physically correct.

## Licensing

| Material | Licence |
|---|---|
| Code (`src/`, `tests/`, `experiments/`, `analysis/`, `tools/`, `scripts/`, `deploy/`, `config/`, `policies/`, `formal/`) | Apache-2.0 (`LICENSE`) |
| Data, results and documentation (`results/`, `data/`, `research/`, `docs/`, `author_verification/`, Data S1, generated tables) | CC BY 4.0 (`LICENSE-DATA`) |
| Document S1 (PDF), supplementary figures and article figures | not licensed here: preprint of submitted work; the published article's licence will apply (`LICENSE-DATA`, section 3) |

Third-party notices (SKAB, which is not redistributed; Python packages; base images): `NOTICE`.
