# Ambiguities and inconsistencies found while building the oracle

Sources: **SPEC** = PROTOCOL_SPECIFICATION.md, **SM** = STATE_MACHINE.md, **MS** = MANUSCRIPT_SECTIONS_III_IV.tex,
**TF** = TRACE_FORMAT.md. `[An]` references in `oracle.py` and `test_oracle.py` point here. Items are ordered
roughly by how likely they are to produce a difference in differential testing. "Chosen" is what `oracle.py` does.

## A1. Successor whose `prev` contradicts a committed predecessor: ACCEPT or CONFLICT?

- SPEC 5.1: `if state(s) = COMMITTED:  ACCEPT (...)` / `else: CONFLICT (EQUIVOCATION | LINK_MISMATCH)`, where
  `s ← slot(e)` is the arriving message's own slot.
- MS Alg. 1: "remove every slot that changed from COMMITTED to CONTESTED (own or predecessor) from derived data",
  then `\lIf{$|s.\mathit{versions} \cup s.\mathit{implied}| = 1$}{commit raw $m$ under $H(m)$; \Return ACCEPT}`.
- SM M1 row 12: "provenance-invalid event | `prev` contradicts known neighbour | CONFLICT LINK_MISMATCH | →CONTESTED".

**Chosen:** the algorithm. The successor is `ACCEPT` and authoritative; the predecessor becomes CONTESTED.
**Other reading:** the successor is `CONFLICT LINK_MISMATCH`. Row 12 does not say which slot becomes CONTESTED.

## A2. Output encoding is not specified

- TF: `"reasons": {msg_id: str},  // short reason code`. No code is defined for ACCEPT (SPEC calls
  `IN_ORDER | AHEAD | LATE ; LIVE | RECOVERED` "annotations").
- SPEC 5: `REJECT UNAUTHORIZED:reason`. Neither the sub-reasons nor the order of checks inside the PDP is defined.
- TF: `index_of_review_event_as_str`. It could be the index within `events` or among review events only.

**Chosen:** ACCEPT → `IN_ORDER`/`AHEAD`/`LATE`; DUPLICATE → `RETRY`/`SUSPECTED_REPLAY`; CONFLICT →
`EQUIVOCATION` (the slot already had a version) else `LINK_MISMATCH`; `UNAUTHORIZED:DEVICE|PATH|ASSET|ORIGIN`;
review index = 0-based position in `events`.
**For the comparator:** compare dispositions strictly; map the other implementation's ACCEPT reasons to one value
and compare only the `UNAUTHORIZED` prefix.

## A3. `discretionary` release when the revocation has no `t_comp`

- SPEC 2: "revocations with effective time `t_rev` and optional compromise time `t_comp`".
- SPEC 6: "`discretionary` (V3 default and all reported campaigns: `obs.ts < t_comp`; ...)".

**Chosen:** the condition cannot be satisfied, so the review is `REFUSED`.
**Other readings:** use `t_rev` instead (`obs.ts < t_rev`), or treat "no compromise declared" as releasable.

## A4. Fate of a quarantine case after a failed release, and what "one case" means

- SPEC 6 names only one failure: "If the re-run returns CONFLICT, the version is recorded as evidence ... and the
  case is closed as RELEASE_FAILED; nothing becomes authoritative."
- SM (LOST release row): "no authoritative admission on failure (RELEASE_FAILED)".
- TF: "There is at most one quarantine case per distinct message bytes."
- MS: "Each quarantined receipt opens a case"; "A release re-runs admission with only the original quarantine
  reason waived".

**Chosen:** every executed re-run closes the case, whichever check fails. The re-run never opens a new case. A later
quarantine of the same bytes neither changes the reason (the first one is the "original") nor reopens a closed case.
Later reviews give `NO_CASE`.
**Other readings:** keep the case open after a non-CONFLICT failure (a later review could succeed, e.g. after a
policy change); take the latest quarantine reason (matters when a FUTURE_TS or SEQ_JUMP quarantine is followed by
a releasable one for the same bytes); open a new case.

## A5. A release re-run that returns DUPLICATE

This is reachable in three ways: a redelivery of a committed observation older than `h_max` (quarantined STALE_TS,
because freshness precedes Rule L); a buffered redelivery under a revoked key; or the same content admitted through
another relay while the case was open. TF offers only `RELEASED | REFUSED | NO_CASE`; SPEC names only CONFLICT as a
failure; SM speaks of "no authoritative admission on failure".

**Chosen:** `REFUSED` (nothing is admitted) and the case is closed. **Other reading:** `RELEASED`.

## A6. High-water mark of an empty stream, and what a gap is

- SPEC 5.1: `if seq > hw(did, ep) + max_seq_jump: QUARANTINE SEQ_JUMP`; `if e lies in a closed (LOST) gap`.
- SPEC 12: "sequence jump quarantined above high-water mark"; "open gaps declared LOST".

Neither `hw` nor "gap" is defined.
**Chosen:** `hw = -1` before the first admitted version of `(did, ep)`, so the first message of an epoch jumps when
`seq >= max_seq_jump`. `hw` counts admitted versions (including CONFLICT), not implied digests or quarantined
receipts. Every sequence number skipped when `hw` advances, including `0 .. first-1`, is a gap opened at that
moment. A late arrival fills one number without resetting the age of the others.
**Other readings:** `hw = 0` (boundary moves by one); no jump check for a new epoch; no gap below the first number
seen (those slots would never become STALE_SLOT).

## A7. Tick phase and boundaries

- SPEC 5: `advance ticks to t   # gap closure, taint application, checkpoints`.
- SM: "ABSENT (in open gap) | gap age > `gap_close_ms` | tick | LOST".

The tick interval is one second, but its phase and whether the tick at exactly `t` runs first are not stated.
**Chosen:** ticks at multiples of 1000 ms of verifier time; ticks `<= t` run before the event at `t`; age strictly
greater than `gap_close_ms`. A gap-fill arriving after the threshold but before the next tick is `ACCEPT LATE`.

## A8. Scope of the release exemption from taint

SPEC 6: "A slot committed by an authorized REVOKED_BUFFERED release is exempt from this selector only while
`RELEASE_EVIDENCE_OK` still holds under the current revocation record". A release may have waived only the *relay*
key's revocation; the *origin* key may be revoked later.
**Chosen:** still exempt if `obs.ts < t_comp` of the origin key.
**Other reading:** exempt only for keys whose revocation was actually waived, so this slot would be tainted.

## A9. Origin kind against policy

- SPEC 7: `devices[did] = {assets, origin ∈ {device, gateway}, schemas, active}`.
- MS: "states whether a device must sign its observations or may be gateway-attested".

**Chosen:** exact match. A device-signed statement for a `signing: false` device is `UNAUTHORIZED`.
**Other reading:** "may be" also permits a device signature, so `ACCEPT`.

## A10. Order of the two key checks

SPEC 5: `for K in {K_o, K_w}:` is set notation, yet "the first failing check determines the disposition".
**Chosen:** `K_o` then `K_w`, each through revoked → nbf → expiry. Example: expired origin key plus revoked relay
key gives `QUARANTINE KEY_EXPIRED`; checking all revocations first would give `REVOKED`/`REVOKED_BUFFERED`.

## A11. The `prev` constraint

- SPEC 3.1: "(null iff `seq = 0`)".
- SPEC 5.1: `if seq > 0: add obs.prev to slot(did, ep, seq−1).implied` (no null test).
- MS: `\lIf{$\mathrm{seq} > 0$ \textbf{\textup{and}} $\mathrm{obs.prev} \neq \bot$}{add obs.prev to ...}`.

TF allows `prev_msg: null` with any `seq`.
**Chosen:** not MALFORMED; a null `prev` asserts nothing; `prev` on `seq = 0` is ignored. Read literally, the SPEC
pseudocode would add "null" as a digest and contest the predecessor.

## A12. Prose invariants against the admission order

- MS Table 2: "identical message twice: retry or redelivery / exact replay → duplicate; no state change".
- SM row 3: "exact duplicate (transport redelivery) | same `cd` | DUPLICATE RETRY or SUSPECTED_REPLAY".
- SM I4: "≥ 2 distinct validly signed contents for `e` ⇒ CONTESTED".
- Algorithm 1 runs credential, policy and freshness checks *before* Rule L, and MS defines `V(e)` as "the set of
  admitted content digests".

**Chosen:** the algorithm. A redelivery after `h_max`, after revocation or after key expiry is QUARANTINE or REJECT
(it may open a case), not DUPLICATE. A validly signed second content that fails an earlier check does not contest
the slot.

## A13. Which epoch's opening starts the drain

- SPEC 5.1: `t − open_time(max_ep) > epoch_drain`.
- SPEC 12: "older epoch accepted after a newer epoch opened".

**Chosen:** the formula, using only the newest epoch's first admission. An epoch two generations old is accepted
within the drain of the newest one, even if an intermediate epoch opened long ago.
**Other reading:** measure from the first newer epoch.

## A14. When taint is applied, and the end of the trace

SPEC puts "taint application" at ticks; SM's condition is "revocation observed"; TF asks for the state "after
processing everything up to end_t" and has no `status_refresh_ms`.
**Chosen:** a revocation is observed at its event and the selector runs at once. In a one-off comparison on 5000
random traces (not kept in the test file) this gave the same output as tick-by-tick application. The one difference
left: if `end_t` falls before the first tick after a revocation, a tick-only implementation would still list the
slot. Events with `t > end_t` (not expected) get
dispositions but do not change `authoritative`.

## A15. `tamper: "origin_sig"`

TF: `"tamper" corrupts the named signature or the relay-to-observation binding.` Since `odig` covers `osig`, a
signature corrupted *after* relaying would fail the binding check first (`BINDING_MISMATCH`).
**Chosen:** `INTEGRITY_OBS` (the relay bound the bad signature); otherwise that code is unreachable. The disposition
is `REJECT` either way.

## A16. Releasable reasons

TF: "STALE_TS, STALE_SLOT, STALE_EPOCH and REVOKED_BUFFERED cases only". SM row: "(STALE_TS, STALE_EPOCH,
REVOKED_BUFFERED, …)". SPEC 6: "KEY_EXPIRED; not a releasable reason for the automated reviewer" (which suggests a
human might).
**Chosen:** the TF list. Other cases are `REFUSED` without a re-run and stay open (so again `REFUSED` later).

## A17. RETRY requires a committed slot

SPEC 5.1: `DUPLICATE RETRY  if s COMMITTED ∧ same relay workload ∧ ...`. MS Alg. 1: "DUPLICATE (RETRY if same
relay and within window, else SUSPECTED\_REPLAY)". **Chosen:** SPEC.

## A18. Rotation grace for live messages

SPEC 6 "(buffered data signed before expiry)" and MS "intended for buffered data" suggest buffered only; Algorithm 1
applies the grace to every message. **Chosen:** Algorithm 1.

## A19. Review model

MS: "The automated reviewer of the experiments releases a case only if hash links corroborate it"; SM §6 adds the
`oneshot`/`defer` rules and selective holds (PBTI-SH), which would make some committed observations
non-authoritative. **Chosen:** TF's plain authorized release (no corroboration test); selective holds not modelled.

## A20. The two algorithm listings differ

MS Alg. 1 omits `K_w.kind = workload` and the `nbf` check (`KEY_NOT_YET_VALID`). **Chosen:** SPEC.

## A21. Wording of the content digest

SPEC 3.3: "`cd = SHA-256(JCS(obs))` (excludes the signature, so the same content re-signed under a rotated key would
be a *conflict*; ...)". Excluding the signature cannot by itself make re-signed content differ; it differs only
because `kid` is a field of `obs`. **Chosen:** the origin key id is part of `cd`.

## A22. Numbers

SPEC 3.3: "integers within ±2^53" (I-JSON's interoperable range stops at 2^53−1) and "`5.0` vs `5`" are identical.
**Chosen:** `|n| <= 2^53`; integral floats are canonicalised in `ep`, `seq`, `ts` and `value`; out of range →
`REJECT MALFORMED`.

## Design observation (not a divergence risk)

SPEC 4 gives each edge workload its own epoch namespace for legacy devices (`ep = 1000·g + boot_g`), but
`STALE_EPOCH` compares epochs numerically per device. After a gateway with a larger `g` has relayed a legacy device,
data for that device from a gateway with a smaller `g` turns STALE_EPOCH once `epoch_drain` passes, however new it
is (relevant to gateway handover or redundant polling).

---

# Specification version 1.1 (`spec_oracle_v2.py`, `test_oracle_v2.py`)

Below, **SPEC** = version 1.1 of PROTOCOL_SPECIFICATION.md and **SM** = STATE_MACHINE.md as it stands with 1.1.
`spec_oracle.py` stays the version 1 oracle. Items A1-A9, A11-A15 and A17-A22 apply to both.

* **A10 is resolved.** SPEC 5 now orders the key checks by kind (validity start of both keys, then revocation of
  both, then expiry of both). Which key is looked at first within one kind cannot be observed.
* **A16 is resolved** as far as waiving goes: SPEC 6 says KEY_EXPIRED, FUTURE_TS and SEQ_JUMP "are never waived".
  Whether such a case stays open is still not said; the reading of A16 (it stays open) is kept.

## A23. Validity start: per receipt or per statement?

- SPEC 6: "the not-before of both keys is judged at *receipt*, before revocation, and is never releasable".
- SM I11: "No statement becomes authoritative unless it was received, no later than it became authoritative, at a
  time when both its keys had reached their validity start; in particular an authorized release never admits a
  statement received under a not-yet-valid key."

**Chosen:** per receipt (the main clause of I11; Algorithm 1 takes one receipt). The same bytes received again after
the validity start are judged afresh: they can be accepted, or quarantined and then released.
**Other reading** (the last clause taken alone): once any receipt was rejected KEY_NOT_YET_VALID, the statement can
never be released.

## A24. Revocation observed before a key's validity start

SM M3 draws only `ACTIVE/EXPIRED → REVOKED`; nothing leads from NOT-YET-VALID to REVOKED. SPEC 6 REV-1 has no such
limit ("after the verifier observes a revocation of key `K`").
**Chosen:** the revocation is recorded when observed. Receipts before the validity start are KEY_NOT_YET_VALID, later
ones REVOKED / REVOKED_BUFFERED. **Other reading:** a key cannot be revoked before it is valid.

## Design observation for 1.1 (not a divergence risk)

A buffered statement under a revoked key is quarantined as REVOKED_BUFFERED even when one of its keys is already past
the rotation grace, because revocation is checked before expiry. That case has a releasable reason but can never be
released: expiry is never waived and only gets older, and the one release attempt closes the case [A4].

---

# AUD-14: reviewer credential window

Files: `spec_oracle_v3.py`, `test_oracle_v3.py`. **SPEC** = version 1.1 of PROTOCOL_SPECIFICATION.md, whose section 6 now has
the rule "Reviewer credential (AUD-14)" (section 13, limit (1), says the window "is now checked"); **TF** = TRACE_FORMAT.md
with its optional top-level field `reviewer` (`{"nbf": int, "exp": int}`) and the note added under the `review` event.
Items A1-A24 apply to `spec_oracle_v3.py` unchanged: it is `spec_oracle_v2.py` plus one condition in `Verifier.review()`,
and a trace without `reviewer` gives the output of `spec_oracle_v2.py` (compared on 300 random traces in the tests).

The rule as implemented: a decision at verifier time `t` (the `t` of the `review` event) is accepted only if
`nbf <= t <= exp`, both ends inclusive, no rotation grace. Outside that window it is `REFUSED`: nothing is re-run, no state
changes and the case stays open, so a later decision on it is judged as before. The text leaves four points open (A25-A28);
what it does settle is listed after them.

## A25. A decision outside the window about a message with no open case: NO_CASE or REFUSED?

- SPEC 6: "a review decision is accepted only while the reviewer's credential is valid at the time `t` at which the
  verifier applies the decision"; "A decision outside the validity window is refused as INVALID_REVIEWER_CREDENTIAL:
  nothing is re-run, admission state is unchanged, and the case stays open and can be decided again".
- TF (`review`): "releases the open quarantine case (if any) of that message's bytes at time t"; "otherwise it is refused
  (REFUSED), nothing is re-run and the case stays open". The verdicts are RELEASED | REFUSED | NO_CASE.
- SPEC 13, limit (1), lists what is checked of "a review decision" (signature, credential kind and subject, revocation,
  policy authorization) and adds the window to that list.

Both texts describe the refusal through "the case" that "stays open", which presupposes one, and TF gives NO_CASE for the
absence of an open case. Neither says which applies when both are true: a message that was accepted or rejected (no case),
a case that an earlier decision closed, or a message id the trace never sent (NO_CASE already in `spec_oracle_v2.py`).

**Chosen:** the case is looked up first. No open case gives `NO_CASE` at any time, inside or outside the window; only a
decision about an open case can be `REFUSED` for its credential. (The brief for this oracle fixes the same reading: a
decision outside the window for a message without an open case "is still NO_CASE".)
**Other reading:** the window gates the decision itself, as the list in SPEC 13 suggests (the credential is checked as
part of any decision, whatever it is about), so every decision outside the window is `REFUSED`, including one about a
message with no case. The readings differ only for decisions outside the window about messages without an open case.

## A26. Revocation of the reviewer's credential (REVIEWER_REVOKED)

- SPEC 6: "a revoked credential is refused as well (REVIEWER_REVOKED)".
- TF: `reviewer` has `nbf` and `exp` only. A `revoke` event names a key of `keys` (kind `device` or `workload`); the
  reviewer's credential is not one of them and has no identifier. SPEC gives no time from which a revocation of this
  credential takes effect (REV-1 speaks of keys).

**Chosen:** not modelled, because no trace can express it. A `revoke` event never affects the reviewer; the clause is
quoted in the code where the check would stand.
**Other readings:** a `revoke` event whose `key` names the reviewer's credential, or an extra field such as
`reviewer.revoked_at`. Both would extend TF, so comparing with an implementation that revokes reviewer credentials needs
that extension first.

## A27. The refusal codes are not in the output

- SPEC 6 names INVALID_REVIEWER_CREDENTIAL and REVIEWER_REVOKED; TF's output for a review is `RELEASED | REFUSED | NO_CASE`.

**Chosen:** both are `REFUSED`; the codes appear in comments only, so the output vocabulary of TF is unchanged. Not
observable either way: whether the credential or the reason of the case is checked first when both would refuse
(KEY_EXPIRED, FUTURE_TS and SEQ_JUMP are never waived, so that decision is `REFUSED` without a re-run and the case stays
open [A16]).
**Other reading:** report the code (a new verdict or an additional output field), which TF does not provide.

## A28. A `reviewer` field that is `null` or incomplete

- TF: `"reviewer": {"nbf": int, "exp": int}`, "optional ...; absent = valid throughout". Neither JSON `null` nor an object
  with only one bound is mentioned.

**Chosen:** `null` is read as absent; an object without `nbf` or `exp` raises `KeyError`, like any other missing field of a
trace.
**Other readings:** `null` as an error; a missing bound as unbounded on that side.

## What the text settles (checked, no choice)

- *Which time.* "the time `t` at which the verifier applies the decision" is the `t` of the `review` event (TF: "at time
  t", "the review time t"); a trace has no separate time at which a decision was signed. The time of the receipt plays no
  part: a case opened before `nbf` can be released after it.
- *Boundaries and grace.* "`nbf <= t <= exp`, both ends inclusive, no rotation grace": `t = nbf` and `t = exp` are
  accepted, `t = nbf - 1` and `t = exp + 1` are refused, whatever `rotation_grace_ms` is (the grace of SPEC 6 "Rotation"
  belongs to keys).
- *What a refusal does.* "nothing is re-run, admission state is unchanged, and the case stays open": no version is added
  to a slot, no stream or gap changes, the case is not closed. A second decision about it is `REFUSED` again (not
  `NO_CASE`) while outside the window and runs the re-run once inside, so the rule of A4 (an executed re-run closes the
  case) applies only to decisions inside the window. Ticks go on with the verifier clock as before; they do not depend on
  decisions.
- *Scope.* The window applies to every decision, whatever the reason of the case, and to nothing else: receipts,
  revocations and policy changes are unaffected.
- *Inverted window.* With `nbf > exp` no `t` satisfies the inequality, so every decision about an open case is refused.
- *One credential.* "can be decided again, for example by the same reviewer" allows another reviewer; TF has a single
  `reviewer`, so one credential is modelled.
