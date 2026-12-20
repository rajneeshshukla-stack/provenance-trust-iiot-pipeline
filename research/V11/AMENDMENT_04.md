# V11 protocol, amendment 04: Round 6 confirmation runs (2026-12-17)

Internally recorded only. Written after the independent Round 5 review (which found that the 990 ms p99 of E11-11d is a
single run without host paging counters, while later identical runs gave 220-643 ms) and before the runs below.

## E11-11s: run-to-run spread of the latency tail at 1,000 msg/s
Reference configuration (default collector, reference canonicalizer), 480 s as E11-11d, monitored: PBTI and B2, three
runs each, order PBTI(seed 3), B2(3), B2(4), PBTI(4), PBTI(5), B2(5). Each run starts only when the host has been quiet
for 30 s (median CPU below 15 %, no page-input burst above 1,000 pages/s), waiting at most 10 minutes.

**Disturbed-run flag (reported; not excluded):** during the run, mean host CPU of 30 % or more, mean processor speed
below 145 %, or the 95th percentile of host pages input above 1,000 per second. **Excluded** only under the paging rule
of Amendment 02 (guest swap, memory-full stall above 0.5 %, or host page-file rise above 10 points).

**Report:** every run; for each system the median and range of p99 over all reference-configuration runs at 1,000 msg/s
(E11-11d, the instrumented E11-11n default arm, the two E11-11r reference runs, and these), with and without flagged
runs; keep-up by the Amendment 01 criterion. No value is chosen as "the" tail; claims use the range.

## Check for AUD-12 reachability
The 315-run sample of the campaigns (one seed per cell, as in the revalidation) with a counter of receipts whose origin
or relay key is not yet valid at arrival. Expected: none. Any non-zero count is reported.

**Deviation (recorded 2026-12-17 14:40 UTC).** At about 14:35 UTC Claude Code stopped the campaign shell and the host
memory watchdog for low system memory (the watchdog's own samples to 14:35:00 showed at least 4.0 GB available and
2.8 GB commit headroom). Runs 1-3 had completed (PBTI seed 3; B2 seeds 3 and 4). Run 4 (PBTI seed 4) was cut off at
457 of 480 s and is kept, not used. Runs 5 (PBTI seed 5) and 6 (B2 seed 5) were not started. Hypotheses, rules and
reporting are unchanged; the report covers the completed runs and states the shortfall. Whether the three missing runs
are made later depends on the authors.

**Resumption (recorded 2026-12-17 15:34 UTC, commit ce2d3f0, before the runs; first stated here as 15:36, corrected after review).** In a bounded post-audit phase the authors asked for
the three missing runs. They are made in the planned order, PBTI seed 4, PBTI seed 5, B2 seed 5, with the same
configuration, disturbance flag, paging rule and keep-up criterion; the interrupted attempt of seed 4 is not used (its
records are kept with the suffix `_interrupted_attempt1`). Environment checked unchanged: Windows 26300.10251, WSL
3.0.5.0, kernel 6.18.58.1, High-performance power plan. The host watchdog is restarted and the runs wait for commit
headroom. All runs, old and new, are reported.
