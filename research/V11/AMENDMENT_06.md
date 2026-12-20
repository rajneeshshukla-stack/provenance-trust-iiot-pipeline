# V11 protocol, amendment 06: adoption of audit corrections AUD-13 and AUD-14 (recorded 2026-12-18)

Internally recorded only. The authors authorized both corrections after the independent audit of the AUD-12 correction
(`12_Independent_Review/REMEDIATION_AUDIT.md`, findings F1 and F5). This is not a new research round. The candidate is
frozen only after the checks below; the final performance measurements (Amendment 05) run on the frozen candidate.

## What changes
- **AUD-13, crash recovery** (`src/pbti/v11/durable.py`): merge of branch `proposal/recovery-authority`. Replay skips the
  re-admission receipts that a release logged; `recover()` takes the release-evidence policy, witness and compromise bounds; a
  replayed review that decides differently from the recorded one stops recovery.
- **AUD-14, reviewer credential window** (`src/pbti/verifier.py`, `_apply_review`): a review decision is accepted only if the
  reviewer's credential is valid at the decision time, `nbf <= t <= exp` with no rotation grace; otherwise the decision is
  refused (`INVALID_REVIEWER_CREDENTIAL`) and the case stays open. All verifier variants inherit the check (B5 and the
  corrected B5 call the base `_apply_review`).
- Specification (section 6 review release, section 13), trace format (optional `reviewer` credential window), the
  specification oracle (updated from the revised specification alone by a separate AI instance), the differential generator
  (the extended generator also varies the reviewer window), three new mutants, tests and the registered-file record
  (`research/CORRECTIONS.json`: the corrected hash of `verifier.py` is now the hash after both changes; the AUD-12-only hash
  is kept as an intermediate).

## What the changes can affect
- **Simulation campaigns** cannot be affected if no review decision is ever made with a credential outside its window.
  Argument: every reviewer credential is issued valid from 60 s before time zero (or earlier) to at least ten years later
  (`AutoReviewer.provision` defaults; the comparator and audit harnesses `-60_000..10^12` and `-10^7..10^13`), and the
  verifier's time is the simulation clock. Checks: (a) every issuance site inspected; (b) the stored rows searched for
  `INVALID_REVIEWER_CREDENTIAL` (the evaluated code returns it only for a bad signature, kind or subject); (c) one seed of
  every cell of every campaign that makes review decisions re-executed with the final candidate, counting every firing of
  the new refusal, compared with the stored rows (timing fields excluded).
- **Crash recovery and the durable store** are not called by any simulation campaign or performance run.
- **Performance** is measured only on the frozen candidate. The partial run that had started on commit 20e0fa6 (first step
  `ab_disk_ram` only) is kept as pre-freeze evidence and is not used.

## Targeted verification (all with the final candidate; results to `results/v11/correction/`)
Re-run, because the change can reach them: the full unit test suite; the new tests; deterministic release traces (40),
identity controls and crash recovery (E11-12) with the new reviewer cases under the three release-evidence policies;
the differential comparison against the updated oracle (standard and extended generator, 20,000 traces each); mutation
testing (the 33 earlier mutants and the three new ones); the AUD-12 enumeration (2,304 traces) and minimal cases; the
lifecycle, implementation and lifecycle-matrix checks; the comparator reference model (14,280); the instrumented
re-execution of the review-making campaign groups.
Not repeated, with the reason: the Rule L bounded check and the other admission-only checks (they do not call the review
code; `git diff` of `verifier.py` shows only `_apply_review` changed beyond the AUD-12 correction); the formal ProVerif
models (no review credential timing); campaign groups that make no review decision.

## Stop rule
If any run fires the new refusal, or a re-executed row differs from the stored row, the affected campaign is re-executed in
full and the difference reported. If a check fails, the candidate is not frozen and no performance run starts.
