# V11 protocol, amendment 02: completing the disk-backed runs and diagnosing the latency stalls (2026-12-17)

Internally recorded only, like the protocol it amends. Written at about 08:45 UTC, after the results of the completed
Amendment 01 steps (E11-11a-c, e-f, j-l, E11-07, E11-11d) and the incomplete overload run were known, and before any
of the steps below ran.

## 1. Second interruption
The first disk-backed campaign was stopped at about 03:59 UTC, during the overload run, when the host's committed
memory reached 16.6 of 17.2 GB (page file 1 GB). The watchdog watched physical memory only; it now also stops a run
when commit headroom falls below 1.5 GB once or 2.0 GB three samples running. The partial run is kept in
`results/v11/perf_disk_interrupted_2026-12-17/` and is not used.

State before resuming (host): commit limit 17,190 MB, committed 11,318 MB, available 7.3 GB, page file 1 GB
(system-managed), WSL stopped, 184 GB free on C:. WSL: 7.8 GB memory, 2 GB swap (unused), 943 GB free on ext4.

## 2. Overload run shortened
E11-11g runs 150 s instead of 240 s (planned in Amendment 01; 300 s in the plan before the memory finding). The rate is
unchanged (1.15 x median closed-loop PBTI rate). The verifier keeps every accepted message, so a 240 s run commits
about 490,000 messages and needs about 5 GB in the WSL virtual machine, which does not leave the 2 GB of host commit
headroom required above. Achieved rate, backlog growth and latency growth are the quantities of interest; all are
established within the run.

## 3. Paging and resource measurements added
`guarded_run.py` now records, each second, the guest's swap-in and swap-out pages, major page faults, direct-reclaim
and compaction stalls, and CPU, memory and I/O pressure-stall time (`/proc/pressure`). The host monitor adds Pages
Input/sec, Pages Output/sec and page-file use. The measured code is unchanged.

A timing step is **paging-affected**, and its values are not used as definitive evidence, if during the step the guest
swapped any page, guest memory "full" stall time exceeded 0.5 % of the step's duration, or host page-file use rose by
more than 10 percentage points. The Amendment 01 steps predate these counters; their success records show 0 MB guest
swap in cgroups with swap disabled. Host paging during them was not measured.

## 4. E11-11n revised before its first run (exploratory)
Development seed 101 (not the evaluation seed 1), PBTI, 1000 msg/s, 300 s. Every garbage collection is timed, and
every ingest or commit call above 100 ms is recorded with its CPU time and page faults; each second also gets a time
budget (messages, time in ingest, commit and collection). Arm `default` keeps the
collector as measured; arm `nogc` disables the cyclic collector in the verifier process only, as a causal check, and
counts afterwards the unreachable objects that only the collector could have freed.

**Attribution rule.** A stall onset is the first second of a run of seconds with p99 above 300 ms, after the first
30 s. Its size is the backlog at the onset divided by the rate. It is attributed to a cause if one event of that cause,
lasting at least 100 ms and at least half the stall size, started in the 2.5 s before the onset.

**Decision rule.** If at least 80 % of onsets in arm `default` are attributed to garbage collection, and arm `nogc` has
fewer than half as many onsets, E11-11o is run. Otherwise the identified cause is investigated instead, under a further
amendment.

## 5. E11-11o (conditional; secondary configuration; fixed before E11-11n results)
Cyclic collector off in the verifier process (reference counting unchanged; no code of the method changes) against the
default, for **PBTI and B2 alike**, at 1000 msg/s with a fresh seed 2, 300 s per run as in E11-11n, paired and in one
session (first written as 360 s; shortened before E11-11n ran, when E11-11g showed about 8 kB of virtual-machine
memory per message, which would have left no commit headroom above the watchdog limit). The reported primary values remain those of the default configuration; E11-11o is reported as a sensitivity
result, whatever it shows. Before it counts, a functional-equivalence check must pass: on one fixed input stream,
collector on (twice, as a control) and off give identical dispositions and identical stored inputs, evidence records,
registry and current values (signatures on checkpoints excluded), and the unit tests pass with the collector disabled.

## 6. E11-11p (added 2026-12-17 before it ran; optimization investigation, secondary)
Closed-loop (20,000 messages, 5 repetitions) and component (3 repetitions) measurements of B2, B3 and PBTI with the
reference canonicalizer and with the byte-identical fast canonicalizer already used, and checked, by the campaign
runners (`src/pbti/v11/fastcanon.py`). Paired, fresh process per run. It counts only if, on one fixed stream per system,
both variants give identical dispositions and stored data. The reported values remain those of the reference
implementation; the gain, if any, is reported as an implementation optimization not part of the measured system.

## 8. E11-11q: runs of 15 minutes (added 2026-12-17 after E11-11g, before it ran)
The acceptance criterion recorded for Reviewer 2 point 18 asks for sustained series over runs of at least 15 minutes.
The runs at 1000 msg/s (480 s) do not meet it and cannot be lengthened on this host (verifier memory). E11-11q runs
**PBTI and B2 for 900 s** at the same rate, chosen at start time: the largest of 500, 400 and 350 msg/s for which the
host commit headroom then available, less 8 kB per offered message of PBTI (the peak virtual-machine memory per
message seen in E11-11g), stays at or above 2.0 GB. The lower rate is a limit of this host and is reported as such.

## 7. Notes on the pilot
A smoke test of the new scripts (not a result) passed the equivalence check for PBTI and B2 and showed that with the
collector off the sustained harness accumulates cyclic garbage, apparently from polling its input queue (about 38,000
unreachable objects after 4,000 messages, against 6 in the queue-free equivalence run). Collector-off is therefore a
sensitivity configuration, not a deployment setting; E11-11o reports the leaked objects, and any deployable mitigation
needs its own amendment.
