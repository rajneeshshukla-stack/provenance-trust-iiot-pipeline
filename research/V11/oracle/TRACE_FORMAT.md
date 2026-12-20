# Trace format for the specification oracle

A trace is a JSON object:

{
 "params": {"skew_max_ms": int, "h_max_ms": int, "retry_window_ms": int, "rotation_grace_ms": int,
            "max_seq_jump": int, "epoch_drain_ms": int, "gap_close_ms": int,
            "on_revoked_buffered": "quarantine" | "reject"},
 "release_evidence": "discretionary" | "none",
 "reviewer": {"nbf": int, "exp": int},                          // optional: validity window of the reviewer's credential (ms);
                                                                // absent = valid throughout
 "devices":  {did: {"asset": aid, "signing": bool}},          // signing=false: legacy device (gateway-attested)
 "gateways": {gid: {"relay": [did, ...]}},                     // each gateway is an edge workload
 "keys":     {kid: {"kind": "device" | "workload", "owner": did | gid, "nbf": int, "exp": int}},
 "events":   [ ... ],                                          // non-decreasing "t" (verifier time, ms)
 "end_t":    int
}

Events:
 {"t", "type": "msg", "id": str, "did", "aid", "ep": int, "seq": int, "prev_msg": str | null, "value": number,
  "ts": int, "origin_key": kid, "gateway": gid, "relay_key": kid, "mode": "live" | "buffered",
  "tamper": null | "origin_sig" | "relay_sig" | "binding"}
     One message arriving at the verifier.  The observation statement is (did, aid, ep, seq, ts, value,
     origin_key, prev) with a single fixed schema; "prev" is the content digest of the observation statement of
     message "prev_msg" (whether or not that message was admitted), or null.  Messages with identical statement
     fields have identical content digests; identical statement and relay fields give identical message bytes.
     "tamper" corrupts the named signature or the relay-to-observation binding.
 {"t", "type": "revoke", "key": kid, "t_comp": int | null}      // revocation effective at t
 {"t", "type": "policy", "gateway": gid, "relay": [did, ...]}   // new policy version from t on
 {"t", "type": "review", "message": id}
     An authorized reviewer releases the open quarantine case (if any) of that message's bytes at time t.
     The reviewer may release STALE_TS, STALE_SLOT, STALE_EPOCH and REVOKED_BUFFERED cases only.
     There is at most one quarantine case per distinct message bytes.
     The decision is accepted only while the reviewer's credential is valid at the review time t (`reviewer.nbf <= t <=
     reviewer.exp`, specification section 6, "Reviewer credential"); otherwise it is refused (REFUSED), nothing is re-run
     and the case stays open.

Required output of the oracle function run(trace) -> dict:
{
 "dispositions": {msg_id: "ACCEPT" | "DUPLICATE" | "CONFLICT" | "QUARANTINE" | "REJECT"},   // for every msg event
 "reasons":      {msg_id: str},                                  // short reason code
 "reviews":      {index_of_review_event_as_str: "RELEASED" | "REFUSED" | "NO_CASE"},
 "authoritative": sorted list of [did, ep, seq, value] that are authoritative after processing everything up to
                  end_t (committed, not contested, not tainted)
}
