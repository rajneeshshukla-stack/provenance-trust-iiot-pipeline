# Environment A performance measurements: kept, superseded (Amendment 08)

Amendment 08 (the authors' workspace, `04_Experiments/Correction/AMENDMENT_08.md`, sha256 714ab417...) moved the performance
measurements of both implementations to environment B: one Amazon EC2 m7i.2xlarge instance, both campaigns in the same boot (the MQTT/TLS steps of both were
re-measured in a second boot; supplement Section S12).
Every performance measurement listed below was taken on environment A, the original laptop (Windows 11, WSL2). They are kept
unchanged as records and are superseded. No claim uses them, except that the synchronization count of supplementary Table S61 (fdatasync and fsync
calls in one 20,000-message run) was counted once on environment A with the same SQLite settings and is labelled
so there; it describes the configuration's synchronization pattern and enters no comparison. No comparative statistic
combines them with environment B
(Amendment 08, sections 2 and 7).

| Path | What it is |
|---|---|
| `perf_disk_evaluated/`, `host_evidence_evaluated/`, `E11-07_complexity_evaluated.json`, `E11-07_complexity_run1_evaluated.json` | the evaluated implementation's campaign (Rounds 3-6), moved under these names by Amendment 05 |
| `perf_disk/`, `E11-07_complexity.json` | the frozen candidate's final campaign on A, 2026-12-18 05:55-07:13Z: its five finished steps (ab_disk_ram, storage, storage_verify, payload, complexity) |
| `perf_disk_interrupted_candidate/` | partial outputs of the two interrupted attempts of `sust_pbti1000` on A (2026-12-18) |
| `perf_disk_prefreeze_20e0fa6/` | a pre-freeze partial run that started by itself (Amendment 06; kept, never used) |
| `perf_disk_interrupted_2026-12-17/` | the interrupted fourth E11-11s run (Round 6; kept, not used) |
| `perf_tmpfs_2026-12-16/` | the tmpfs-backed measurements that Amendment 01 replaced by disk-backed ones |
| `tables_superseded_environment_A/tabS48_complexity.tex` | Table S48 as generated on A (Round 6); `tables/tabS48_complexity.tex` now holds the reported environment B version (2026-12-20) |

The files of `perf_disk/`, `perf_disk_interrupted_candidate/` and `E11-07_complexity.json` are covered by the evidence
manifest `05_Raw_Results/PC_correction/perf_interruption_20261218/MANIFEST.sha256` of the authors' workspace and stay at these
paths. Environment B's results are in `perf_ec2/<job>/candidate/` and `perf_ec2/<job>/evaluated/`.
