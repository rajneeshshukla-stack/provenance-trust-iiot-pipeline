# V11 evaluation protocol (internally prespecified)

Version 1.0. Frozen by commit and `PROTOCOL_V11.sha256` before any run on seeds >= 3001. **Internally recorded only:**
it has not been deposited with an external registry, and its hashes show that files are unchanged, not when they were
written.

## 1. Questions
1. Which design factor produces the differences between the two containment-and-release configurations: the scope of
   containment, the release operation, or the feed-resumption rule?
2. Do the earlier comparisons hold on data untouched by the development of the corrected comparator?
3. How do the release-evidence conditions trade exposure against availability when an attacker exploits them?
4. How do horizon, margins, rare events, attacker evidence, identity hardening and multiple verifiers change the
   picture?

## 2. Disclosure
Written after all earlier results (stages V2-V9) were known and after development runs of the new variants on seeds 1-2
(S05, S99, the revocation scenarios, the single-fork workload and the impersonation sweep). Predictions are informed by
those runs. Fresh seeds guard against seed-specific artefacts, not against design knowledge. The designer of the new
variants also wrote this protocol and the analysis.

## 3. Code under test
`src/pbti/v11/` (variants, pair tracer, multi-verifier, metrics, accelerator), `experiments/v11/` (runner, workloads,
configs), `analysis/v11/analyze_v11.py`. The V4 freeze-listed modules are unchanged. The default feed variant is
field-for-field identical to the corrected comparator (`tests/v11/test_variants.py`). The canonicaliser accelerator
(`--fastcanon`) is used for these campaigns; 28 development runs (6,228 non-timing fields) were identical with and without
it (`results/v11/fastcanon_equivalence.json`).

## 4. Arms
| Arm | Containment | Release | Feed resumption | Review |
|---|---|---|---|---|
| PBTI | identity | - | - | none |
| PBTI-R-60/10 / -ev | identity | re-runs admission (quarantine reason waived) | - | one-shot R=60 s, C=10 s / event, deferring |
| B5-60/10 / -ev | feed | direct | all hold cases decided | as above |
| B5s | feed | none | never | none |
| B5-RA-60/10 / -ev | feed | re-admission at release time | all decided | as above |
| B5-RT0-60/10 | feed | re-admission; validity windows and freshness at receipt time | all decided | one-shot |
| B5-FC-60/10 | feed | direct | fork cases decided | one-shot |
| B5-W60-60/10 | feed | direct | all decided, or 60 s after detection | one-shot |
| B5-RA-FC-60/10 | feed | re-admission | fork cases decided | one-shot |
| BP | identity, all versions authoritative | - | - | none |
| PBTI-SH | identity plus selective holds (registered V4 arm) | - | - | none |
| PBTI-H | identity, mandatory prev and epoch advance <= 1 | - | - | none |
| MV-part4 / rr4 / rand4 | four verifiers: partitioned by device / round robin / random | - | - | none |

## 5. Workloads
Registered E1-E15 and the mixed workload (unchanged code). New: heterogeneous device rates, bursty production,
correlated uplink outage, forks on many feeds, a single brief fork (all in `experiments/v11/workloads.py`), revocation
with buffered data (benign, backdating gateway attacker, understated compromise time) and an impersonation boundary
scenario. Payload-size variation is evaluated only in the wall-clock performance study, because virtual-time outcomes do
not depend on payload size.

## 6. Experiments
| Id | Status | Design | Seeds | Runs |
|---|---|---|---|---|
| E11-01 | confirmatory | E5, E8, E11b, mixed x 14 arms | 3001-3030 | 1680 |
| E11-01R | confirmatory replication | other 12 workloads x PBTI, PBTI-R, B5-60/10, B5-ev, B5s | 3001-3010 | 600 |
| E11-02 | confirmatory | 5 new workloads x 8 arms | 3001-3020 | 800 |
| E11-05 | confirmatory | 3 revocation scenarios x {PBTI-R, B5} x 4 release conditions; PBTI control | 3001-3020 | 540 |
| E11-03 | exploratory | review workloads x PBTI, PBTI-R, B5; drain 600 s; horizons 10-600 s | 3001-3020 | 240 |
| E11-08 | exploratory | impersonation duration {10, 80, 150 s} x genuine-arrival probability {0, 0.5, 1} x consistent/leaky x 4 arms | 3001-3010 | 720 |
| E11-09 | exploratory | 16 workloads x PBTI, PBTI-H (benign cost) | 3001-3005 | 160 |
| E11-10 | exploratory | E5, E6, E11/12, mixed x PBTI and three multi-verifier routings | 3001-3010 | 160 |

Release conditions in E11-05: none; discretionary; witness reachable from the gateway during the outage
(witness-local); witness reachable only while the uplink is up (witness-uplink).

## 7. Outcomes and analysis
Registered outcome definitions, margins and procedures of V4 (O1, O2, NLX, W, AV5; margins 1 observation, 1 % of the
median reachable observations, 60 record-seconds, 0.6 s, 0.01), imported from `analysis/analyze_v4.py`. Family = one
campaign x one outcome over the comparisons listed in `analyze_v11.py`; Holm correction; percentile bootstrap (10,000);
Wilcoxon signed-rank. Additions: withheld time split into delay, interruption, lost-after-availability and never
(authoritative at horizon or not); sustained availability AV5S (first available within 5 s and never withdrawn);
Clopper-Pearson 95 % bounds on the per-run probability of retaining any forgery; sign-flip permutation check where
paired differences take three or fewer distinct values; classification under margins x0.25-x4 (E11-01, E11-02); tail of
forged-authority duration per pair.

## 8. Predictions (evaluated mechanically by `PREDICTIONS` in analyze_v11.py)
P1 replication: with the one-shot schedule, B5 matches PBTI on O1 in all four review workloads, withholds more beyond
margin in E5, E8 and mixed, and has less exposure beyond margin in mixed. P2 matched review: B5 and PBTI-R are identical or
equivalent on O1/O2; one-shot B5 withholds more beyond margin in E5, E8 and mixed; event-driven B5 and PBTI-R are
equivalent on W and NLX in all four. P3 release operation: re-admission changes neither O1 nor NLX; O2 is identical in E5,
E8, E11b and within the margin (possibly non-zero) in mixed. P4: with matched release semantics (B5-RA vs PBTI-R, one-shot)
B5 still withholds more beyond margin in E5, E8 and mixed, i.e. the extra withholding is not due to the release
operation. P5: fork-case resumption leaves O1 unchanged and reduces W in the mixed workload. P6: the branch-preserving
response retains more forgeries and has more exposure than PBTI in E5 and mixed. P7: after a single brief fork, either
alternative resumption rule reduces withholding beyond margin; with the specified rule B5 withholds more than PBTI beyond
margin in all five new workloads. R1: under the backdating attacker, discretionary release admits forgeries and the local
witness admits none. R2: the uplink-only witness recovers nothing (O2 identical to none); the local witness recovers
within the margin of the discretionary condition. R3: with an understated compromise time the local witness admits
forgeries. M1/M2: partitioned routing is identical to one verifier; round-robin routing retains more forgeries in E5.

A prediction fails if any listed cell falls outside its allowed classes. Failed predictions are reported as failed; no
arm, parameter, margin or comparison is changed after results are seen. Any later change is a recorded deviation and the
affected results are labelled exploratory.

## 9. Exclusions and validity checks
A run with an error is reported and its seed is excluded from paired comparisons in that cell. Audited runs
(first seed of each cell) must pass the independent auditor including decision replay; every traced run's final
authoritative set must equal the pipeline's. A failed check invalidates the affected cell until the cause is fixed
(at most three corrective attempts), after which the whole cell is rerun and the change recorded.

## 10. Budget and limitations
One laptop (4 cores, 8 threads) under WSL2; about 4,900 runs, several hours. Limitations: single host, synthetic
workloads, automated reviewer, the witness and identity authority trusted by assumption, variants written by the same
AI-assisted process as the analysis.
