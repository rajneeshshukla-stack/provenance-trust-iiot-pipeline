# V11 protocol, amendment 03: testing the queueing explanation of the latency tail (2026-12-17)

Internally recorded only. Written after E11-11n and E11-11p, before the run below.

## E11-11n outcome (exploratory) and what follows from the pre-set rule
Only 2 of 4 stall onsets coincided with a garbage-collection pause of the required size, below the 80 % of
Amendment 02, so **E11-11o is not run**. With the collector disabled the tail was no better (one onset; p99 765 ms
against 273 ms in that run). Reading the per-second time budget: in calm seconds the verifier was busy (ingest plus
commit) for about 0.78 s of every second at 1000 msg/s, and in the spike seconds the time per message rose from
about 0.60 to 0.83 ms; the onsets without a long collection, including the one with the collector off, coincided
with lower CPU speed or other load on the laptop. This suggests that the tail is queueing at high utilization,
triggered by slowdowns and by collection pauses.

## E11-11r (pre-registered test of that explanation; optimization investigation, secondary)
If the explanation is right, reducing PBTI's time per message should shorten its tail. The fast canonicalizer of
E11-11p (byte-identical; about 17 % less component time) is installed in the verifier process only.

Sustained, 1000 msg/s, 300 s, seed 2, one session: PBTI reference, fast, fast, reference (order counterbalanced);
B2 fast, reference. The load generator is unchanged in every run.

**Deviation (recorded 12:16 UTC, before runs 3-6):** a planned Windows Update restart at 10:59 UTC (KB5143579; host
build now 26300.10251) cut off run 3 after 114 of 300 s. Runs 1 and 2 had completed. The interrupted run is kept and
not used; runs 3-6 are run after the restart in one new session, in the planned order. Each pair therefore stays
within one session, but the two PBTI pairs are on different sides of the host update. Hypotheses, prediction and
falsification rule are unchanged. Pair 1 had already been seen (p99 higher with the fast canonicalizer), so the
prediction can no longer hold; runs 3-6 complete the planned design.

**Prediction:** in both PBTI pairs the fast canonicalizer gives a lower p99 latency and fewer seconds with p99 above
300 ms; B2's p99, far from saturation, changes by less than a factor of two. **Falsification:** if PBTI's p99 is not
lower in both pairs, the explanation is not supported and is reported as such. Reported primary values remain those of
the reference implementation.
