# PBTI-IIoT — research repository

This repository accompanies the article *"Conflict Containment and Release Policies for Industrial IoT Edge-to-Cloud Data Pipelines: Measured Security–Availability Trade-offs"*
(Rajneesh Shukla and Punit Gupta; revised manuscript for IEEE Access).

| Content | Where |
|---|---|
| Research artifacts of the article: corrected implementation, baselines, testbed, configurations, seeds, per-run results, analysis scripts, analysis plans, reproduction instructions | release **v1.1.0** (commit `00e04ff61d7f`) |
| Supplementary material of the article: Document S1 and Data S1 | `02_Supplementary_Materials/` on this branch |
| Records of two re-executions run by R. Shukla | `author_verification/` (7 November 2026) and `author_verification/revision_v1.1.0/` (21 December 2026) |
| Package of the original submission (V9) | the other folders of this branch, kept as a historical record; the release supersedes them where they differ |

## Use of AI and author verification

The implementation, baselines, tests, scripts, analyses and experiment runs were produced with Claude Code (Anthropic) under
the authors' direction and supervision. Section V-G of the article and Section S14 of Document S1 state, by component, what
the authors reviewed personally, where they reviewed the findings of AI-assisted inspections, and what they re-executed. The
re-executions repeat the same code; no independent external validation or reproduction is claimed.

In the code, comments that call expected values "hand-derived" mean that the values were written from the specification and are
not computed by the implementation; they were derived with AI assistance.

## Package of the original submission (V9): what V9 changed

* **Corrected comparator.** The feed-level comparator B5 had two defects that can disadvantage it (released observations
  held again without new fork evidence; an observation that could stay held without an open review case) and counter
  defects. They are corrected in a separate module, `src/pbti/b5_corrected.py`; the historical module
  `src/pbti/b5.py`, which produced every frozen result and is hash-frozen, is unchanged. The six points the
  specification had left open are stated in `docs/BASELINES.md` (section "B5, corrected implementation (V9)").
  Regression tests: `tests/test_b5_corrected.py`; differential check against the reference model:
  `tools/v9/b5c_refmodel_diff.py`.
* **Reruns.** Every B5/B5S specification of every stage was rerun with the corrected comparator on its original seeds
  (`experiments/v9/run_all_b5c.sh`); rows in `results/v9/raw/` (separate from the frozen rows), with manifests.
* **Attacker-model robustness.** Mixed workload with a consistent impersonator, seeds 21–40, and six control traces
  (`experiments/v9/`; results `results/v9/raw/attacker_*`); exploratory.
* **Analysis.** `tools/v9/build_corrected_results.sh` runs the unchanged analysis scripts on a tree in which only the
  B5/B5S rows are replaced, and `tools/v9/analysis_v9.py` writes the corrected-minus-original comparisons
  (`results/v9/summary/`).

## Layout

```
src/pbti/          implementation (PBTI verifier, baselines B1-B4, historical B5 b5.py, corrected B5 b5_corrected.py,
                   selective holds, reviewer, testbed sim.py, oracle, temporal tracer, ...)
tests/             unit, property, invariant, workflow and regression tests
experiments/       frozen campaign runners (run_campaign.py, run_v4.py, v4_configs/) and V9 runners (v9/)
analysis/          frozen analysis scripts (analyze.py, analyze_v3.py, analyze_v4.py, validate_v4_stats.py)
formal/            locality proof, its review checklist and automated audit, ProVerif models, bounded checks
research/          analysis plans with hashes (V3, V4 and amendment), decision logs, literature and reference-check
                   records (research/literature/reference_check_2026-11-06/)
docs/              protocol, state machine, threat model, baseline specifications, reproduction instructions,
                   historical READMEs (docs/history/)
manuscript/        V9 article and Document S1: LaTeX sources, generated tables and macros, figures with their data
results/raw/       frozen main-evaluation and sensitivity results (historical B5)
results/v4/        frozen re-execution, review-schedule and selective-hold results and summaries (historical B5)
results/v7/        earlier automated audits, reference model, re-execution and exploratory analyses
results/v9/        corrected-comparator reruns, robustness campaign, reference-model check, summaries and the
                   verification record (results/v9/summary/verification_record.json)
tools/             re-execution kit, audit tools, earlier-stage analysis and figure scripts (tools/v7/), V9 tools,
                   manuscript build tools
```

The frozen analysis scripts write their outputs to `paper/generated` and `paper/figures`, and
`tools/v9/regenerate_analysis.sh` composes the article's generated files in `paper_v7/generated`; these output
directories are created when the scripts run (normally inside a scratch copy of the repository) and are not part
of the package. Directory and file names such as `v3_`, `v4/`, `A1_review` and `tools/v7/` are the identifiers
under which the stages were run; they are kept because recorded hashes and manifests refer to them (Document S1
maps every stage to its identifiers).

## Quick start

```sh
python3 -m pip install -r requirements.txt
python3 -m pytest -q tests                          # or: make test
python3 scripts/verify_prereg_hashes.py             # or: make frozen
tools/v9/build_corrected_results.sh manuscript      # or: make results-v9 (about 5 min)
sh tools/manuscript/build_all.sh manuscript         # or: make paper (full TeX Live)
```

Full instructions, run times and the third-party dataset (SKAB, not redistributed): `docs/REPRODUCTION.md`.

> Scope: PBTI provides verifiable evidence about identity, integrity, authorization, provenance and processing history
> within its threat model. It does **not** establish that a measurement is physically correct.

License: code under Apache-2.0 (`LICENSE`); data, results and documentation under CC BY 4.0, with the exceptions named in
`LICENSE-DATA`. The SKAB dataset used by the replay is GPL-3.0 and is not included (`NOTICE`).
