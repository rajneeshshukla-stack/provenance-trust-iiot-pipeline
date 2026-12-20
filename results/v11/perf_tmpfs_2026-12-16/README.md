# E11-11 first run: databases on RAM-backed storage (superseded, kept as evidence)

Run 2026-12-16 about 20:48-21:02 UTC by `V11_Research_Remediation/04_Experiments/Round_03/post_campaigns.sh` on the
WSL2 laptop. The harness created its SQLite databases with `tempfile.mkdtemp()`, which resolves to `/tmp`; on this
WSL2 installation `/tmp` is `tmpfs` (3.8 GB, mounted by systemd). Audit finding AUD-09.

| File | Content | Status |
|---|---|---|
| `closed_tmpfs.jsonl` | closed-loop throughput, 7 repetitions x 6 systems | complete, RAM-backed |
| `components_tmpfs.jsonl` | per-component time, 3 repetitions x 4 systems | complete, RAM-backed |
| `storage_tmpfs.jsonl` | stored bytes with invalid traffic, 8 cells | complete, RAM-backed |
| `sustained_PBTI_1000_tmpfs_interrupted.jsonl` | sustained run | **interrupted** (stopped by Claude Code, host memory critically low); 0 bytes, no result |

Original names were `results/v11/perf/{closed,components,storage,sustained_PBTI_1000}.jsonl`; `SHA256SUMS` records the
unchanged hashes. The step logs and DONE markers are in `V11_Research_Remediation/05_Raw_Results/R3_post/tmpfs/`; the
master log `R3_post_master.log` keeps its original name. None of these files is used for a manuscript value. The
disk-backed replacement runs are in `results/v11/perf_disk/` (research/V11/AMENDMENT_01.md).
