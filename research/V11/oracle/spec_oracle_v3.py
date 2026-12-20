"""Reference oracle for PBTI admission, specification version 1.1 with the reviewer-credential rule (AUD-14).

This is spec_oracle_v2.py with the one rule that SPEC 6 has gained since, "Reviewer credential (AUD-14)", added to the
review function, taken from the documents alone.  SPEC = PROTOCOL_SPECIFICATION.md 1.1, SM = STATE_MACHINE.md, TF =
TRACE_FORMAT.md, MS = MANUSCRIPT_SECTIONS_III_IV.tex (its quotations are carried over from spec_oracle.py and were not
re-read for 1.1).  "[An]" points at item An of AMBIGUITIES.md (the reading chosen there is implemented).

Behaviour differs from spec_oracle_v2.py only in Verifier.review(), and only for a trace with the top-level field
"reviewer" (TF: {"nbf": int, "exp": int}; "absent = valid throughout"):
  * SPEC 6: "a review decision is accepted only while the reviewer's credential is valid at the time t at which the
    verifier applies the decision" (nbf <= t <= exp, both ends inclusive, no rotation grace).  A decision outside the
    window is REFUSED: nothing is re-run, admission state is unchanged and the case stays open [A25, A27].
  * A decision about a message without an open case is NO_CASE whatever the credential says [A25].
  * The revocation of the reviewer's credential (REVIEWER_REVOKED) has no representation in a trace and is not
    modelled [A26].

Behaviour of spec_oracle_v2.py relative to spec_oracle.py, unchanged here: it differs only in the key checks of
admit(); a reviewed release re-runs admit():
  * SPEC 5 runs them one check at a time: validity start of both keys, then revocation of both, then expiry of
    both.  spec_oracle.py ran revoked -> nbf -> expiry for K_o and then for K_w [A10].
  * SPEC 6 "Validity start": nbf is judged at receipt, before revocation, and is never releasable [A23].

Public function: run(trace: dict) -> dict, as specified in TF.  Standard library only.

Reason codes: the SPEC name of the failing check; DUPLICATE: RETRY | SUSPECTED_REPLAY; CONFLICT:
EQUIVOCATION | LINK_MISMATCH; ACCEPT: IN_ORDER | AHEAD | LATE; policy denial: UNAUTHORIZED:<sub>  [A2].
"""
import hashlib
import json
import math

TICK_MS = 1000                  # time-driven processing runs at one-second ticks [A7]
I_JSON_LIMIT = 2 ** 53          # SPEC 3.3: "integers within ±2^53, no NaN/Infinity"
SCHEMA = "schema-1"             # TF: "with a single fixed schema"
# TF: "The reviewer may release STALE_TS, STALE_SLOT, STALE_EPOCH and REVOKED_BUFFERED cases only."
# SPEC 6 (1.1) agrees: "KEY_EXPIRED, FUTURE_TS and SEQ_JUMP are never waived, and a rejected statement opens no
# case."  (Its FEED_FORK_HOLD belongs to the feed-level comparator, which is not modelled here.)
RELEASABLE = ("STALE_TS", "STALE_SLOT", "STALE_EPOCH", "REVOKED_BUFFERED")


# ------------------------------------------------------------------------------------------ identities
def canonical_number(x):
    # SPEC 3.3: "Benign re-encoding (... `5.0` vs `5`) therefore yields identical digests"
    if isinstance(x, float) and math.isfinite(x) and x.is_integer():
        return int(x)
    return x


def content_digests(messages):
    """{msg_id: cd} for {msg_id: msg event}.

    SPEC 3.3: cd = SHA-256(canonical obs), the signature excluded.  TF: the statement is (did, aid, ep, seq, ts,
    value, origin_key, prev) and prev is the content digest of the statement of message prev_msg "whether or not
    that message was admitted".  prev_msg may name a message that arrives later, so chains are resolved first
    (iteratively: chains can be longer than Python's recursion limit).
    """
    digests = {}
    for start in messages:
        chain, seen, current = [], set(), start
        while current is not None and current not in digests:
            if current in seen:
                raise ValueError("cycle in prev_msg at %r" % current)
            seen.add(current)
            chain.append(current)
            current = messages[current]["prev_msg"]
        for mid in reversed(chain):
            m = messages[mid]
            statement = {field: canonical_number(m[field])
                         for field in ("did", "aid", "ep", "seq", "ts", "value", "origin_key")}
            statement["sch"] = SCHEMA
            statement["prev"] = None if m["prev_msg"] is None else digests[m["prev_msg"]]
            encoded = json.dumps(statement, sort_keys=True, separators=(",", ":"))
            digests[mid] = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    return digests


def is_well_formed(m):
    """PARSE.  SPEC 3.1: ep "int >= 0", seq "int >= 0", ts "int (ms)"; SPEC 3.3: I-JSON numbers only."""
    def is_int(x):      # 5.0 and 5 are the same canonical number (SPEC 3.3)
        x = canonical_number(x)
        return isinstance(x, int) and not isinstance(x, bool) and abs(x) <= I_JSON_LIMIT
    value = m["value"]
    return (is_int(m["ep"]) and m["ep"] >= 0 and is_int(m["seq"]) and m["seq"] >= 0 and is_int(m["ts"])
            and (is_int(value) or (isinstance(value, float) and math.isfinite(value)))
            and m["mode"] in ("live", "buffered"))


# ------------------------------------------------------------------------------------------ state records
class Version:
    """One admitted content of one event identity."""

    def __init__(self, t, m, released_revoked):
        self.t = t                                  # verifier commit time (t_first of the slot)
        self.wid = m["gateway"]                     # relay workload that delivered it first
        self.origin_key = m["origin_key"]
        self.ts = m["ts"]
        self.value = m["value"]
        self.released_revoked = released_revoked    # committed by an authorized REVOKED_BUFFERED release


class Slot:
    """M2: e = (did, ep, seq).  SPEC 5.1: "Each slot keeps `versions` (admitted digests) and `implied`"."""

    def __init__(self):
        self.versions = {}      # cd -> Version
        self.implied = set()    # digests asserted by successors' prev
        self.tainted = False

    def state(self):
        # MS: without an admitted version the slot is ABSENT (or LOST) "even if an expected digest is known";
        # otherwise COMMITTED when V u I "contains exactly one distinct digest", else CONTESTED.
        if not self.versions:
            return "ABSENT"
        return "COMMITTED" if len(self.implied.union(self.versions)) == 1 else "CONTESTED"


class Stream:
    """Per (did, ep): high-water mark, skipped sequence ranges and the time the epoch was opened."""

    def __init__(self, opened_at):
        self.opened_at = opened_at
        self.hw = -1            # nothing admitted yet; sequences start at 0 (SPEC 4: "seq <- 0") [A6]
        self.gaps = []          # (first_seq, last_seq, opened_at)


# ------------------------------------------------------------------------------------------ verifier
class Verifier:
    def __init__(self, trace):
        self.params = trace["params"]
        self.release_evidence = trace["release_evidence"]
        # TF: "reviewer": {"nbf": int, "exp": int} - "optional: validity window of the reviewer's credential (ms);
        # absent = valid throughout".  An explicit null is read as absent, a missing bound is an error [A28].
        reviewer = trace.get("reviewer")
        self.reviewer = None if reviewer is None else (reviewer["nbf"], reviewer["exp"])
        self.keys = trace["keys"]
        # SPEC 7: devices[did] = {assets, origin in {device, gateway}, ...}; workloads[wid] = {relay: [did]}
        self.devices = {did: {"assets": {d["asset"]}, "origin": "device" if d["signing"] else "gateway"}
                        for did, d in trace["devices"].items()}
        self.relay = {gid: set(g["relay"]) for gid, g in trace["gateways"].items()}
        self.messages = {}
        for event in trace["events"]:
            if event["type"] == "msg":
                if event["id"] in self.messages:
                    raise ValueError("duplicate message id %r" % event["id"])
                self.messages[event["id"]] = event
        self.cd = content_digests(self.messages)
        self.tick = 0                # time of the last one-second tick processed
        self.revocations = {}        # kid -> {"t_rev", "t_comp"}
        self.slots = {}              # (did, ep, seq) -> Slot
        self.streams = {}            # (did, ep) -> Stream
        self.max_ep = {}             # did -> newest epoch with an admitted version
        self.cases = {}              # message bytes -> {"reason", "msg", "open"}

    # -------------------------------------------------------------- time, lifecycle and policy events
    def advance(self, t):
        # SPEC 5: "advance ticks to t   # gap closure, taint application".  Gap closure is evaluated against
        # self.tick (see is_lost).  Taint is applied as soon as a revocation is observed (see revoke) [A14].
        self.tick = max(self.tick, t // TICK_MS * TICK_MS)

    def revoke(self, kid, t, t_comp):
        # SPEC 6: "a key stays revoked from its first revocation; a revised record can only make t_comp earlier
        # (conservative merge) and is reported to the verifier again, which re-runs the taint selector."
        old = self.revocations.get(kid)
        if old is not None:
            known = [c for c in (old["t_comp"], t_comp) if c is not None]
            t_comp = min(known) if known else None
            t = min(old["t_rev"], t)
        record = self.revocations[kid] = {"t_rev": t, "t_comp": t_comp}
        self.apply_taint(kid, record)

    def apply_taint(self, kid, record):
        # SPEC 6 REV-2: "if the revocation carries t_comp, every COMMITTED slot whose origin key is K and whose
        # verifier commit time is >= t_comp is flagged TAINTED".  Relay-only keys never match (origin key).
        if record["t_comp"] is None:
            return
        for slot in self.slots.values():
            if slot.state() != "COMMITTED":
                continue
            (version,) = slot.versions.values()
            if version.origin_key != kid or version.t < record["t_comp"]:
                continue
            # SPEC 6: a released slot "is exempt from this selector only while RELEASE_EVIDENCE_OK still holds
            # under the current revocation record" [A8]
            if version.released_revoked and self.release_evidence_ok(version.ts, record):
                continue
            slot.tainted = True

    def release_evidence_ok(self, ts, record):
        # SPEC 6: "policy `none` (never), `discretionary` (... `obs.ts < t_comp` ...)".  Without a t_comp the
        # condition cannot be satisfied [A3].
        if self.release_evidence != "discretionary":
            return False
        return record["t_comp"] is not None and ts < record["t_comp"]

    def set_policy(self, gid, relay):
        # TF: "new policy version from t on"
        self.relay[gid] = set(relay)

    def policy_denial(self, did, aid, wid, origin):
        # SPEC 7 / MS: the policy "assigns devices to assets and schemas, states whether a device must sign its
        # observations or may be gateway-attested, and lists the devices each workload may relay".  The single
        # fixed schema is always allowed.
        device = self.devices.get(did)
        if device is None:
            return "DEVICE"
        if did not in self.relay.get(wid, ()):
            return "PATH"
        if aid not in device["assets"]:
            return "ASSET"
        if origin != device["origin"]:      # exact match in both directions [A9]
            return "ORIGIN"
        return None

    # -------------------------------------------------------------- Algorithm 1
    def admit(self, m, t, waive=()):
        """SPEC 5, ADMIT(m, t): "the first failing check determines the disposition".  -> (disposition, reason)."""
        p = self.params
        if not is_well_formed(m):               # "(obs, osig, rel, rsig) <- PARSE(m) else REJECT MALFORMED"
            return "REJECT", "MALFORMED"

        # "K_o <- key(obs.kid); K_w <- key(rel.wkid) else REJECT UNKNOWN_KEY"
        k_o, k_w = self.keys.get(m["origin_key"]), self.keys.get(m["relay_key"])
        if k_o is None or k_w is None:
            return "REJECT", "UNKNOWN_KEY"
        wid = m["gateway"]
        # "require K_w.kind = workload and K_w.subject = rel.wid"
        if not (k_w["kind"] == "workload" and k_w["owner"] == wid):
            return "REJECT", "KEY_SUBJECT_MISMATCH"
        # "origin <- device if K_o.kind = device and K_o.subject = obs.did; workload if K_o.kind = workload and
        #  K_o.subject = rel.wid else REJECT KEY_SUBJECT_MISMATCH"  (workload origin = policy's "gateway")
        if k_o["kind"] == "device" and k_o["owner"] == m["did"]:
            origin = "device"
        elif k_o["kind"] == "workload" and k_o["owner"] == wid:
            origin = "gateway"
        else:
            return "REJECT", "KEY_SUBJECT_MISMATCH"

        # "VERIFY(K_w, rsig, rel)", then "rel.odig = H(JCS(obs) || osig)", then "VERIFY(K_o, osig, obs)".
        # The simulated corruption names the one check that fails [A15].
        if m["tamper"] == "relay_sig":
            return "REJECT", "INTEGRITY_RELAY"
        if m["tamper"] == "binding":
            return "REJECT", "BINDING_MISMATCH"
        if m["tamper"] == "origin_sig":
            return "REJECT", "INTEGRITY_OBS"

        # SPEC 5 (1.1) applies one kind of check to both keys before the next kind.  Within a kind, either key
        # gives the same disposition and reason, so the order of K_o and K_w cannot be observed.
        keys = ((m["origin_key"], k_o), (m["relay_key"], k_w))

        # "for K in {K_o, K_w}: if t < K.nbf: REJECT KEY_NOT_YET_VALID  # never quarantined, never releasable"
        # SPEC 6: "judged at receipt, before revocation".  Every quarantine outcome comes after this loop, so a
        # receipt that fails it opens no case and no later release can reach it [A23].  A release also passes
        # through here, but that alone would not be enough: the key may have become valid in the meantime.
        for _, k in keys:
            if t < k["nbf"]:
                return "REJECT", "KEY_NOT_YET_VALID"

        # "then revocation of both keys": "if revoked(K, t): if REVOKED_BUFFERED in waive and
        #  RELEASE_EVIDENCE_OK(...): annotate RELEASED_PRE_COMPROMISE; else QUARANTINE REVOKED_BUFFERED if
        #  rel.mode = buffered and policy says so; else REJECT REVOKED"  [A24]
        released_revoked = False
        for kid, _ in keys:
            record = self.revocations.get(kid)
            if record is not None:
                if "REVOKED_BUFFERED" in waive and self.release_evidence_ok(m["ts"], record):
                    released_revoked = True        # annotate RELEASED_PRE_COMPROMISE
                elif m["mode"] == "buffered" and p["on_revoked_buffered"] == "quarantine":
                    return "QUARANTINE", "REVOKED_BUFFERED"
                else:
                    return "REJECT", "REVOKED"

        # "then expiry of both keys": "if t > K.exp: annotate KEY_IN_GRACE if t - K.exp <= grace else
        #  QUARANTINE KEY_EXPIRED" [A18].  Never waived, so it also applies to a release of another reason.
        for _, k in keys:
            if t > k["exp"] and t - k["exp"] > p["rotation_grace_ms"]:
                return "QUARANTINE", "KEY_EXPIRED"

        # "PDP(...)  permit else REJECT UNAUTHORIZED:reason", with the policy version in force at t
        denial = self.policy_denial(m["did"], m["aid"], wid, origin)
        if denial is not None:
            return "REJECT", "UNAUTHORIZED:" + denial

        # "obs.ts <= t + skew_max else FUTURE_TS";  "t - obs.ts <= h_max else STALE_TS"
        if m["ts"] > t + p["skew_max_ms"]:
            return "QUARANTINE", "FUTURE_TS"
        if "STALE_TS" not in waive and t - m["ts"] > p["h_max_ms"]:
            return "QUARANTINE", "STALE_TS"
        return self.history(m, t, waive, released_revoked)

    # -------------------------------------------------------------- Rule L
    def is_lost(self, did, ep, seq):
        # SM M2: "ABSENT (in open gap) | gap age > gap_close_ms | tick | LOST".  A release into a LOST slot adds
        # a version, after which the slot is no longer LOST.
        slot = self.slots.get((did, ep, seq))
        if slot is not None and slot.versions:
            return False
        stream = self.streams.get((did, ep))
        if stream is None:
            return False
        return any(first <= seq <= last and self.tick - opened > self.params["gap_close_ms"]
                   for first, last, opened in stream.gaps)

    def history(self, m, t, waive, released_revoked):
        """SPEC 5.1, HISTORY(obs, rel, t)."""
        p = self.params
        did, ep, seq = m["did"], m["ep"], m["seq"]
        cd = self.cd[m["id"]]
        slot = self.slots.get((did, ep, seq))

        # "if cd in s.versions: DUPLICATE RETRY if s COMMITTED and same relay workload and
        #  t - s.t_first <= retry_window, else SUSPECTED_REPLAY; no state change in either case"  [A17]
        if slot is not None and cd in slot.versions:
            first = slot.versions[cd]
            if slot.state() == "COMMITTED" and first.wid == m["gateway"] and t - first.t <= p["retry_window_ms"]:
                return "DUPLICATE", "RETRY"
            return "DUPLICATE", "SUSPECTED_REPLAY"

        # "if e lies in a closed (LOST) gap: QUARANTINE STALE_SLOT"
        if "STALE_SLOT" not in waive and self.is_lost(did, ep, seq):
            return "QUARANTINE", "STALE_SLOT"
        # "if ep < max_ep(did) and t - open_time(max_ep) > epoch_drain: QUARANTINE STALE_EPOCH"  [A13]
        newest = self.max_ep.get(did)
        if ("STALE_EPOCH" not in waive and newest is not None and ep < newest
                and t - self.streams[(did, newest)].opened_at > p["epoch_drain_ms"]):
            return "QUARANTINE", "STALE_EPOCH"
        # "if seq > hw(did, ep) + max_seq_jump: QUARANTINE SEQ_JUMP"
        stream = self.streams.get((did, ep))
        hw = -1 if stream is None else stream.hw
        if seq > hw + p["max_seq_jump"]:
            return "QUARANTINE", "SEQ_JUMP"

        # The version is admitted as evidence (also when the outcome is CONFLICT).
        if stream is None:
            stream = self.streams[(did, ep)] = Stream(t)
            self.max_ep[did] = max(ep, self.max_ep.get(did, ep))
        slot = self.slots.setdefault((did, ep, seq), Slot())
        had_version = bool(slot.versions)
        slot.versions[cd] = Version(t, m, released_revoked)          # "add cd to s.versions"
        # MS: "if seq > 0 and obs.prev != bottom: add obs.prev to slot(did, ep, seq-1).implied" [A11].  This may
        # turn the COMMITTED predecessor into CONTESTED; it does not change this receipt's disposition [A1].
        if seq > 0 and m["prev_msg"] is not None:
            self.slots.setdefault((did, ep, seq - 1), Slot()).implied.add(self.cd[m["prev_msg"]])
        if seq > hw + 1:        # SPEC 3.1 seq: "gap detection"; skipped sequences form a gap, open from now [A6]
            stream.gaps.append((hw + 1, seq - 1, t))
        stream.hw = max(hw, seq)

        # "if state(s) = COMMITTED: ACCEPT (IN_ORDER | AHEAD | LATE) else CONFLICT (EQUIVOCATION | LINK_MISMATCH)"
        if slot.state() == "COMMITTED":
            return "ACCEPT", "IN_ORDER" if seq == hw + 1 else "AHEAD" if seq > hw + 1 else "LATE"
        return "CONFLICT", "EQUIVOCATION" if had_version else "LINK_MISMATCH"

    # -------------------------------------------------------------- receipts and reviewed release
    def message_bytes(self, m):
        # TF: "identical statement and relay fields give identical message bytes" (tamper alters the bytes)
        return self.cd[m["id"]], m["gateway"], m["relay_key"], m["mode"], m["tamper"]

    def receive(self, m, t):
        disposition, reason = self.admit(m, t)
        if disposition == "QUARANTINE":
            # MS: "Each quarantined receipt opens a case"; TF: "at most one quarantine case per distinct message
            # bytes" - the first reason stays, and a closed case is not reopened [A4]
            self.cases.setdefault(self.message_bytes(m), {"reason": reason, "msg": m, "open": True})
        return disposition, reason

    def reviewer_valid(self, t):
        # SPEC 6, "Reviewer credential (AUD-14)": "a review decision is accepted only while the reviewer's credential
        # is valid at the time `t` at which the verifier applies the decision: its validity start has been reached
        # and its validity end has not passed (`nbf <= t <= exp`, both ends inclusive, no rotation grace)".  TF: t is
        # the time of the review event ("the review time t").  "a revoked credential is refused as well
        # (REVIEWER_REVOKED)" cannot be modelled: no trace field or event revokes the reviewer's credential [A26].
        if self.reviewer is None:
            return True                             # TF: "absent = valid throughout"
        nbf, exp = self.reviewer
        return nbf <= t <= exp

    def review(self, m, t):
        case = self.cases.get(self.message_bytes(m))
        if case is None or not case["open"]:
            return "NO_CASE"                        # also outside the credential's window [A25]
        # SPEC 6 (AUD-14): "A decision outside the validity window is refused as INVALID_REVIEWER_CREDENTIAL: nothing
        # is re-run, admission state is unchanged, and the case stays open and can be decided again".  TF: "refused
        # (REFUSED), nothing is re-run and the case stays open".  The refusal code is not part of the output [A27].
        if not self.reviewer_valid(t):
            return "REFUSED"
        if case["reason"] not in RELEASABLE:
            return "REFUSED"                        # nothing is re-run; the case stays open [A16]
        # SPEC 6: "a release re-runs ADMIT with only the case's quarantine reason waived"
        disposition, _ = self.admit(case["msg"], t, waive=(case["reason"],))
        case["open"] = False                        # RELEASED, or closed as RELEASE_FAILED [A4]
        return "RELEASED" if disposition == "ACCEPT" else "REFUSED"      # DUPLICATE admits nothing [A5]

    # -------------------------------------------------------------- result
    def authoritative(self):
        # TF: "(committed, not contested, not tainted)"
        rows = []
        for (did, ep, seq), slot in self.slots.items():
            if slot.state() == "COMMITTED" and not slot.tainted:
                (version,) = slot.versions.values()
                rows.append([did, ep, seq, version.value])
        return sorted(rows)


def run(trace):
    """Process the events in order (TF: non-decreasing t) and report as specified in TRACE_FORMAT.md."""
    verifier = Verifier(trace)
    result = {"dispositions": {}, "reasons": {}, "reviews": {}}
    end_t = trace["end_t"]
    at_end_t = None
    for index, event in enumerate(trace["events"]):
        t, kind = event["t"], event["type"]
        if t > end_t and at_end_t is None:
            at_end_t = verifier.authoritative()      # TF: "after processing everything up to end_t"
        verifier.advance(t)
        if kind == "msg":
            disposition, reason = verifier.receive(event, t)
            result["dispositions"][event["id"]] = disposition
            result["reasons"][event["id"]] = reason
        elif kind == "revoke":
            verifier.revoke(event["key"], t, event.get("t_comp"))
        elif kind == "policy":
            verifier.set_policy(event["gateway"], event["relay"])
        elif kind == "review":
            target = verifier.messages.get(event["message"])
            result["reviews"][str(index)] = "NO_CASE" if target is None else verifier.review(target, t)
        else:
            raise ValueError("unknown event type %r" % kind)
    verifier.advance(end_t)
    result["authoritative"] = verifier.authoritative() if at_end_t is None else at_end_t
    return result
