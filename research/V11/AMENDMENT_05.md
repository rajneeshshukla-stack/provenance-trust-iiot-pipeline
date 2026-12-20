# V11 protocol, amendment 05: adoption of correction AUD-12 (recorded 2026-12-17 19:20 UTC)

Internally recorded only. Authorized by the authors as a bounded technical remediation (not a new research round). The
correction (branch `fix/aud12-release-validity`) is adopted as the candidate implementation on branch `v11-candidate`;
the evaluated implementation stays on tag `v11-evaluated` and in `evaluated_implementation/`, with every stored result.

## What the change can affect
The candidate differs from the evaluated code only in admission calls where a checked key is not yet valid at verifier
time: it refuses such a call before revocation handling; no other path executes differently. Therefore:
- **Simulation campaigns** cannot be affected if no run ever presents a key before its validity start. Argument: every
  key is issued before time zero (-60 s or earlier) or during a run with `nbf` one second before its issue time, and
  the verifier's time is the simulation clock at delivery. Checks: (a) all issuance sites inspected; (b) every stored
  campaign row's receipt counts searched for `KEY_NOT_YET_VALID`; (c) one seed of every cell of every campaign
  re-executed with the candidate, counting the check and every mid-run issuance, compared with the stored rows (timing
  fields excluded). (c) began at 19:16 UTC, before this record; it tests an implementation property, not a hypothesis.
- **Verification of the implementation** (unit tests, differential comparison, mutation testing, bounded and lifecycle
  checks, deterministic traces) is affected and is re-run with the candidate. The reference oracle is updated to
  specification 1.1 from the specification alone by a separate AI instance (`research/V11/oracle/spec_oracle_v2.py`).
- **Performance** measurements are measurements of the evaluated implementation. Code analysis expects no material
  change, but that is not proof; every performance measurement of E11-11 and E11-07 is **re-run with the candidate**
  under Amendments 01-04 with unchanged configurations, order, criteria and paging/disturbance rules (the 900-s runs at
  the evaluated rate, 500 msg/s). Excepted: the synchronous-call count E11-11m (E11-11m_sync_calls), a property of the
  write path, which the change does not touch (root-level kernel tracing is not repeated).

## Reporting
The article reports the candidate's performance measurements. The evaluated measurements stay in
`results/v11/perf_disk_evaluated/` (host records `host_evidence_evaluated/`) and are cited as such. Differences between
the two are described, not tested for equivalence; no claim of performance equivalence rests on non-significance.
Simulation results stay as stored where (a)-(c) show the change cannot have acted; the article says so.

## Stop rule
If any check finds a firing of the new test in a campaign, or a re-executed row differs from the stored row, the affected
campaign is re-executed in full and the difference is reported.
