# V11 protocol, amendment 01: disk-backed performance measurements (2026-12-16)

Internally recorded only, like the protocol it amends (PROTOCOL_V11.md, which is unchanged). Written after the
RAM-backed results of the first performance run were known.

## 1. Reason
The first E11-11 run (performance with equal durability) created its SQLite databases under `/tmp`, which on this WSL2
installation is `tmpfs`, i.e. RAM (audit finding AUD-09). The run was also stopped during its first sustained test
because host memory became critically low. Its files are kept, renamed, in `results/v11/perf_tmpfs_2026-12-16/`; no
manuscript value comes from them.

## 2. Scope
Only timing, storage and resource measurements and the crash-recovery test used databases. The security campaigns
(E11-01 to E11-10), the differential test and the control traces keep their state in memory and are not rerun; a
sample of each is re-executed to verify that (section 6). Outcomes, margins, seeds, predictions, frozen code and the
analysis are unchanged.

## 3. Environment rules for every timing or storage run
- `TMPDIR` and `SQLITE_TMPDIR` set to `$HOME/pbti_v11/perf_tmp` on the ext4 root filesystem; the harnesses refuse
  RAM-backed directories (`experiments/v11/env_preflight.py`).
- `experiments/v11/guarded_run.py` around every step: records host, kernel, WSL, CPU, memory, swap, filesystem,
  SQLite, git commit and command; samples memory, CPU and disk every second; records the filesystem of every open
  database file; runs the step in its own cgroup with a 5 GB memory limit; stops it if the memory available in WSL
  falls below 1 GB or a host monitor writes a stop file (host available memory below 1.5 GB). Steps run one at a
  time.
- A step counts only if its provenance record says "success". Stopped or failed steps are kept and reported as such.

## 4. Durability statement (applies to every number)
All systems use SQLite WAL with `synchronous=NORMAL` and commit every 200 messages (sustained: or every 10 ms). A
commit is written to the operating system's page cache; SQLite calls `fsync` only around WAL checkpoints. A committed
transaction survives a crash of the process, but the most recent ones can be lost on power failure or operating-system
crash. "Disk-backed" means an ext4 filesystem on a WSL2 virtual disk; it does not mean that each write reached
physical media, which was not verified. The sync calls per system are counted (E11-11m).

## 5. Measurements
| Id | Content |
|---|---|
| E11-11a | closed loop, 7 repetitions, systems B1-B4, PBTI, PBTI-blobs (disk arm of E11-11k) |
| E11-11b | per-component time, 3 repetitions, B2, B3, PBTI, PBTI-blobs (disk arm of E11-11k) |
| E11-11c | stored bytes with invalid traffic, retained and digest-only, with audit |
| E11-11d-g | sustained: PBTI 1000 msg/s 480 s, B2 1000 msg/s 480 s, PBTI 500 msg/s 600 s, PBTI at 1.15 x median closed-loop rate 240 s (planned: 900, 900, 600, 300 s; see below) |
| E11-11h, i | MQTT/TLS, B2 and PBTI at 1000, 1250, 1500 msg/s, 20 repetitions; PBTI blobs-only at 1000 |
| E11-11j | payload size (4, 16, 64, 192 numeric fields), B2, PBTI-blobs, PBTI, 5 repetitions. PROTOCOL_V11 section 5 placed payload-size variation in the wall-clock study, which had not yet measured it |
| E11-11k | RAM-backed against disk-backed, paired and interleaved (exploratory) |
| E11-11l | independent accounting of stored bytes by several definitions (exploratory) |
| E11-11m | count of fsync/fdatasync/msync/sync_file_range/syncfs calls per system (exploratory) |
| E11-07 | complexity study, as planned, now under the guarded runner |
| E11-11n | **post hoc**, added after E11-11d showed latency stalls (p99 990 ms) with the verifier busy: the same PBTI run at 1000 msg/s with every garbage collection timed and slow commits recorded, and a second arm with the collector disabled as a causal check. Exploratory; the reported values remain those of the default configuration |

**Shortened sustained runs.** A 30 s pilot of the new harness (not a result) showed the PBTI verifier's resident
memory growing by about 5.7 kB per message, because evidence records, registry state and raw inputs stay in memory.
The planned 900 s at 1000 msg/s would need about 5 GB for the verifier alone on a laptop whose WSL instance is limited
to 8 GB, which is how the first run exhausted host memory. PBTI and B2 at 1000 msg/s are therefore both 480 s, the
overload run 240 s. The memory growth is reported as a limit on continuous operation without state pruning.

The components and closed-loop runs of E11-11k use a fresh process for every run (the first run used one process for
all repetitions). One sustained run per condition is descriptive evidence, without confidence intervals.

**Criteria for sustained and broker runs** (added 2026-12-17 03:26 UTC, while the first sustained run was running and before any
sustained or broker result was read). A sustained run *keeps up* if the achieved rate is at least 99 % of the offered
rate, the backlog after the run is below one second of offered messages, and the fitted backlog slope after the first
30 s is below 1 % of the offered rate; otherwise it is reported as not keeping up. A broker cell keeps up if the median
committed rate is at least 99 % of the offered rate. Latency and memory are reported without a threshold.

## 6. Revalidation of results that did not depend on storage
Re-executed with disk-backed temporary storage and compared field by field with the stored results (timing fields
excluded): the crash-recovery test E11-12 (it did use databases, on RAM-backed storage), the release-time
authorization traces E11-06, the identity controls E11-09, the legacy-handover trace, the first 2,000 traces of the
differential test E11-13, and one seed of every cell of every campaign (315 runs). Classification of each campaign as
unaffected, potentially affected, confirmed affected, needing targeted revalidation or complete rerun is recorded in
`V11_Research_Remediation/14_Research_Evidence/storage_audit/`.

## 7. Reading the results
The RAM-backed values are not reported as results. If a disk-backed value differs materially from them or from the
submitted values, the difference is reported and the claims that use it are revised; no configuration is selected for
a favourable number.
