# Pre-freeze partial performance run (not used for any reported result)

Candidate commit 20e0fa6 (version 1.1 with the AUD-12 correction only, before the AUD-13 and AUD-14 corrections of
Amendment 06). Started by `04_Experiments/Correction/drive_perf.ps1` at 2026-12-18T02:39:42Z. Only the first step ran:
`ab_disk_ram` (E11-11k), complete (exit 0, 1,178.5 s, no paging, minimum available memory 7,114 MB). At 03:01:08Z the run was
paused at that step boundary on the authors' instruction, so that the corrections and their verification come first. The next
step (`storage`) was refused at start; nothing was interrupted mid-step.

Host records of this run: `05_Raw_Results/PC_correction/perf_host_prefreeze_20e0fa6/`. The time written inside its `STOP`
file (02:53:58Z) is when the stop watcher was armed; the file was written at about 03:01:08Z.

These files describe a candidate that no longer exists. The final measurements are taken on the frozen candidate and write
to `results/v11/perf_disk/`. This folder is kept as evidence and is not read by any table or document builder.
