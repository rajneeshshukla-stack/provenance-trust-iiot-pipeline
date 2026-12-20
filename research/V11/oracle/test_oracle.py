"""Hand-derived scenarios for oracle.py (PBTI admission).

Every expected value below was derived from the four documents in this directory, not from running the
oracle.  SPEC = PROTOCOL_SPECIFICATION.md, SM = STATE_MACHINE.md, MS = MANUSCRIPT_SECTIONS_III_IV.tex,
TF = TRACE_FORMAT.md.  "[An]" marks an expectation that depends on the reading chosen in item An of
AMBIGUITIES.md; another reading would give another expected value.

Run with:  python test_oracle.py
"""
import copy
import random
import sys
import traceback

from spec_oracle import run

FOREVER = 10 ** 12

PARAMS = {"skew_max_ms": 5000, "h_max_ms": 3_600_000, "retry_window_ms": 30_000, "rotation_grace_ms": 3_600_000,
          "max_seq_jump": 100_000, "epoch_drain_ms": 3_600_000, "gap_close_ms": 3_600_000,
          "on_revoked_buffered": "quarantine"}
# d1, d2 sign their own observations; L1 is a legacy device (gateway-attested).
DEVICES = {"d1": {"asset": "a1", "signing": True},
           "d2": {"asset": "a2", "signing": True},
           "L1": {"asset": "a3", "signing": False}}
# g2 may relay d1 only, so d2 and L1 are unauthorized through g2.
GATEWAYS = {"g1": {"relay": ["d1", "d2", "L1"]}, "g2": {"relay": ["d1"]}}


def key(kind, owner, nbf=0, exp=FOREVER):
    return {"kind": kind, "owner": owner, "nbf": nbf, "exp": exp}


KEYS = {"k_d1": key("device", "d1"), "k_d2": key("device", "d2"), "k_g1": key("workload", "g1"),
        "k_g1b": key("workload", "g1"), "k_g2": key("workload", "g2")}


# ------------------------------------------------------------------------------------------------ builders
def msg(t, mid, seq=0, prev=None, value=1, ts=None, did="d1", aid=None, ep=1, okey=None, gw="g1", rkey=None,
        mode="live", tamper=None):
    if okey is None:  # a signing device signs with its own key, a legacy device is attested by the gateway key
        okey = ("k_" + did) if DEVICES[did]["signing"] else ("k_" + gw)
    return {"t": t, "type": "msg", "id": mid, "did": did, "aid": DEVICES[did]["asset"] if aid is None else aid,
            "ep": ep, "seq": seq, "prev_msg": prev, "value": value, "ts": t if ts is None else ts,
            "origin_key": okey, "gateway": gw, "relay_key": ("k_" + gw) if rkey is None else rkey,
            "mode": mode, "tamper": tamper}


def again(original, t, mid, **changes):
    """Redelivery: the same statement (same ts!) and, unless changed, the same relay fields, at time t."""
    event = dict(original, t=t, id=mid)
    event.update(changes)
    return event


def revoke(t, kid, t_comp=None):
    return {"t": t, "type": "revoke", "key": kid, "t_comp": t_comp}


def policy(t, gateway, relay):
    return {"t": t, "type": "policy", "gateway": gateway, "relay": list(relay)}


def review(t, mid):
    return {"t": t, "type": "review", "message": mid}


def trace(events, release="discretionary", keys=None, end_t=None, **params):
    return {"params": dict(PARAMS, **params), "release_evidence": release, "devices": copy.deepcopy(DEVICES),
            "gateways": copy.deepcopy(GATEWAYS), "keys": dict(KEYS, **(keys or {})), "events": events,
            "end_t": end_t if end_t is not None else events[-1]["t"] + 10_000}


def expect(result, outcomes=None, reviews=None, auth=None):
    """outcomes: {msg_id: "DISPOSITION REASON"} for EVERY msg of the trace ("UNAUTHORIZED" matches any sub-reason)."""
    problems = []
    if outcomes is not None:
        if set(outcomes) != set(result["dispositions"]):
            problems.append("message ids differ: %s" % (set(outcomes) ^ set(result["dispositions"])))
        for mid, want in outcomes.items():
            disposition, reason = want.split(" ")
            got_d = result["dispositions"].get(mid)
            got_r = result["reasons"].get(mid, "")
            ok = got_d == disposition and (got_r == reason or (reason == "UNAUTHORIZED"
                                                              and got_r.startswith("UNAUTHORIZED:")))
            if not ok:
                problems.append("%s: expected %s, got %s %s" % (mid, want, got_d, got_r))
    if reviews is not None:
        got = [result["reviews"][k] for k in sorted(result["reviews"], key=int)]
        if got != reviews:
            problems.append("reviews: expected %s, got %s" % (reviews, got))
    if auth is not None:
        want = sorted([list(a) for a in auth])
        if result["authoritative"] != want:
            problems.append("authoritative: expected %s, got %s" % (want, result["authoritative"]))
    if problems:
        raise AssertionError("\n      ".join(problems))


# ------------------------------------------------------------------------------------- admission order
def test_parse_keys_and_signatures_come_first():
    # SPEC 5: "Checks are applied in this order; the first failing check determines the disposition."
    # PARSE -> key lookup -> K_w kind/subject -> origin kind/subject -> relay sig -> odig -> origin sig.
    t = 10_000
    r = run(trace([
        msg(t, "malformed_and_unknown", seq=-1, okey="nope"),
        msg(t, "unknown_origin_and_bad_sig", okey="nope", tamper="relay_sig"),
        msg(t, "unknown_relay", rkey="nope"),
        msg(t, "relay_key_of_other_gw", rkey="k_g2", tamper="relay_sig"),
        msg(t, "relay_key_is_device_key", rkey="k_d1"),
        msg(t, "origin_key_of_other_device", okey="k_d2", tamper="origin_sig"),
        msg(t, "bad_relay_sig", tamper="relay_sig"),
        msg(t, "bad_binding", tamper="binding"),
        msg(t, "bad_origin_sig", tamper="origin_sig"),  # [A15]
    ]))
    expect(r, {"malformed_and_unknown": "REJECT MALFORMED",
               "unknown_origin_and_bad_sig": "REJECT UNKNOWN_KEY",
               "unknown_relay": "REJECT UNKNOWN_KEY",
               "relay_key_of_other_gw": "REJECT KEY_SUBJECT_MISMATCH",
               "relay_key_is_device_key": "REJECT KEY_SUBJECT_MISMATCH",
               "origin_key_of_other_device": "REJECT KEY_SUBJECT_MISMATCH",
               "bad_relay_sig": "REJECT INTEGRITY_RELAY",
               "bad_binding": "REJECT BINDING_MISMATCH",
               "bad_origin_sig": "REJECT INTEGRITY_OBS"}, auth=[])


def test_credentials_then_policy_then_freshness():
    # SPEC 5: signatures, then per key (K_o, then K_w [A10]): revoked, nbf, expiry; then PDP; then freshness.
    t = 10_000
    extra = {"k_old": key("device", "d1", exp=1000), "k_gold": key("workload", "g1", exp=1000),
             "k_future": key("device", "d1", nbf=20_000)}
    r = run(trace([
        revoke(5000, "k_d2"),
        revoke(5000, "k_g2"),
        msg(t, "expired_and_unauthorized", okey="k_old", aid="zz"),
        msg(t, "bad_sig_and_expired", okey="k_old", tamper="origin_sig"),
        msg(t, "unauthorized_and_stale", aid="zz", ts=-10 ** 7),
        msg(t, "unauthorized_and_future", aid="zz", ts=10 ** 7),
        msg(t, "revoked_and_unauthorized", did="d2", aid="zz"),
        msg(t, "revoked_buffered_and_unauthorized", did="d2", aid="zz", mode="buffered", seq=1),
        msg(t, "origin_expired_relay_revoked", okey="k_old", gw="g2"),
        msg(t, "origin_revoked_relay_expired", did="d2", rkey="k_gold"),
        msg(t, "not_yet_valid", okey="k_future"),
    ], keys=extra, rotation_grace_ms=1000))
    expect(r, {"expired_and_unauthorized": "QUARANTINE KEY_EXPIRED",
               "bad_sig_and_expired": "REJECT INTEGRITY_OBS",
               "unauthorized_and_stale": "REJECT UNAUTHORIZED",
               "unauthorized_and_future": "REJECT UNAUTHORIZED",
               "revoked_and_unauthorized": "REJECT REVOKED",
               "revoked_buffered_and_unauthorized": "QUARANTINE REVOKED_BUFFERED",
               "origin_expired_relay_revoked": "QUARANTINE KEY_EXPIRED",
               "origin_revoked_relay_expired": "REJECT REVOKED",
               "not_yet_valid": "REJECT KEY_NOT_YET_VALID"}, auth=[])


def test_freshness_boundaries():
    # SPEC 5: "obs.ts <= t + skew_max else FUTURE_TS; t - obs.ts <= h_max else STALE_TS".
    t = 10_000_000
    r = run(trace([
        msg(t, "lead_ok", seq=0, ts=t + 5000, value=10),
        msg(t, "lead_too_far", seq=1, ts=t + 5001, value=11),
        msg(t, "age_ok", seq=2, ts=t - 3_600_000, value=12),
        msg(t, "too_old", seq=3, ts=t - 3_600_001, value=13),
    ]))
    # seq 1 was only quarantined, so hw is still 0 when seq 2 arrives: AHEAD.
    expect(r, {"lead_ok": "ACCEPT IN_ORDER", "lead_too_far": "QUARANTINE FUTURE_TS",
               "age_ok": "ACCEPT AHEAD", "too_old": "QUARANTINE STALE_TS"},
           auth=[("d1", 1, 0, 10), ("d1", 1, 2, 12)])


# ------------------------------------------------------------------- equivocation and predecessor links
def test_equivocation():
    # SPEC 5.1: ">= 2 distinct digests" => CONTESTED; further versions are CONFLICT; a duplicate of a version
    # of a contested slot is SUSPECTED_REPLAY because RETRY requires "s COMMITTED".
    m0 = msg(1000, "m0", seq=0, value=1)
    m1 = msg(2000, "m1", seq=1, prev="m0", value=2)
    m1b = msg(3000, "m1b", seq=1, prev="m0", value=99)
    m1c = msg(3500, "m1c", seq=1, prev="m0", value=100)
    r = run(trace([m0, m1, m1b, m1c, again(m1, 4000, "m1_again"), again(m1b, 4100, "m1b_again"),
                   msg(5000, "m2", seq=2, prev="m1", value=3)]))
    expect(r, {"m0": "ACCEPT IN_ORDER", "m1": "ACCEPT IN_ORDER", "m1b": "CONFLICT EQUIVOCATION",
               "m1c": "CONFLICT EQUIVOCATION", "m1_again": "DUPLICATE SUSPECTED_REPLAY",
               "m1b_again": "DUPLICATE SUSPECTED_REPLAY", "m2": "ACCEPT IN_ORDER"},
           auth=[("d1", 1, 0, 1), ("d1", 1, 2, 3)])


def test_successor_contradicting_committed_predecessor():
    # MS Alg.1: the disposition depends on the arriving message's OWN slot; the predecessor becomes contested.
    # [A1]: SM M1 row 12 would instead say CONFLICT LINK_MISMATCH for m1.
    ghost = msg(900, "ghost", seq=0, value=7, tamper="origin_sig")  # never admitted, only a prev target
    m0 = msg(1000, "m0", seq=0, value=1)
    m1 = msg(2000, "m1", seq=1, value=2, prev="ghost")
    r = run(trace([ghost, m0, m1, again(m0, 2500, "m0_again")]))
    expect(r, {"ghost": "REJECT INTEGRITY_OBS", "m0": "ACCEPT IN_ORDER", "m1": "ACCEPT IN_ORDER",
               "m0_again": "DUPLICATE SUSPECTED_REPLAY"}, auth=[("d1", 1, 1, 2)])


def test_predecessor_contradicting_an_admitted_successor():
    # SM M2: "ABSENT | first version cd, implied digest != cd ... CONTESTED | LINK_MISMATCH"; then a second
    # version that matches the implied digest is an EQUIVOCATION and the slot stays contested (absorbing).
    x = msg(3000, "x", seq=0, value=7, ts=500)
    r = run(trace([msg(1000, "m1", seq=1, prev="x", value=2), msg(2000, "y", seq=0, value=5), x]))
    expect(r, {"m1": "ACCEPT AHEAD", "y": "CONFLICT LINK_MISMATCH", "x": "CONFLICT EQUIVOCATION"},
           auth=[("d1", 1, 1, 2)])


def test_two_successors_imply_different_predecessors():
    # V empty, I = {x, y}: still ABSENT ("even if an expected digest is known"); the first version of slot 0
    # then makes |V u I| = 2 whatever it is.
    y = msg(500, "y", seq=0, value=8, tamper="relay_sig")  # never admitted
    x = msg(3000, "x", seq=0, value=7, ts=500)
    r = run(trace([y, msg(1000, "m1a", seq=1, prev="x", value=2), msg(2000, "m1b", seq=1, prev="y", value=3), x]))
    expect(r, {"y": "REJECT INTEGRITY_RELAY", "m1a": "ACCEPT AHEAD", "m1b": "CONFLICT EQUIVOCATION",
               "x": "CONFLICT LINK_MISMATCH"}, auth=[])


def test_null_prev_asserts_nothing():
    # MS Alg.1: "if seq > 0 and obs.prev != bottom: add obs.prev to ... implied"; prev on seq 0 is ignored. [A11]
    r = run(trace([msg(1000, "m0", seq=0, value=1), msg(2000, "m1", seq=1, prev=None, value=2),
                   msg(3000, "n0", did="d2", seq=0, prev="m0", value=3)]))
    expect(r, {"m0": "ACCEPT IN_ORDER", "m1": "ACCEPT IN_ORDER", "n0": "ACCEPT IN_ORDER"},
           auth=[("d1", 1, 0, 1), ("d1", 1, 1, 2), ("d2", 1, 0, 3)])


# -------------------------------------------------------------------------------------------- duplicates
def test_duplicates_retry_and_replay():
    # SPEC 5.1: RETRY iff committed, same relay WORKLOAD, t - t_first <= retry_window; else SUSPECTED_REPLAY.
    # SPEC 3.3: 1 and 1.0 are the same canonical content.
    m0 = msg(1000, "m0", value=1)
    r = run(trace([
        m0,
        again(m0, 2000, "retry"),
        again(m0, 2500, "reencoded", value=1.0),
        again(m0, 2550, "reencoded_integers", ts=1000.0, ep=1.0, seq=0.0),  # added after code review
        again(m0, 2600, "rotated_relay_key", relay_key="k_g1b"),
        again(m0, 2700, "buffered_retry", mode="buffered"),
        again(m0, 2800, "other_path", gateway="g2", relay_key="k_g2"),
        again(m0, 31_000, "edge_of_window"),
        again(m0, 31_001, "after_window"),
    ]))
    expect(r, {"m0": "ACCEPT IN_ORDER", "retry": "DUPLICATE RETRY", "reencoded": "DUPLICATE RETRY",
               "reencoded_integers": "DUPLICATE RETRY",
               "rotated_relay_key": "DUPLICATE RETRY", "buffered_retry": "DUPLICATE RETRY",
               "other_path": "DUPLICATE SUSPECTED_REPLAY", "edge_of_window": "DUPLICATE RETRY",
               "after_window": "DUPLICATE SUSPECTED_REPLAY"}, auth=[("d1", 1, 0, 1)])


def test_redelivery_is_still_subject_to_earlier_checks():
    # Freshness and revocation precede Rule L in Algorithm 1, so a late redelivery is quarantined/rejected.
    # The release of that STALE_TS case ends in DUPLICATE: nothing is admitted, so REFUSED. [A5]
    m0 = msg(1000, "m0", value=1)
    r = run(trace([m0, again(m0, 101_001, "stale_copy"), review(102_000, "stale_copy"), revoke(110_000, "k_d1"),
                   again(m0, 110_500, "copy_after_revocation")], h_max_ms=100_000))
    expect(r, {"m0": "ACCEPT IN_ORDER", "stale_copy": "QUARANTINE STALE_TS",
               "copy_after_revocation": "REJECT REVOKED"}, reviews=["REFUSED"], auth=[("d1", 1, 0, 1)])


# ----------------------------------------------------------------------------------------- legacy devices
def test_legacy_devices():
    # SPEC 2: legacy device -> the relaying workload is the gateway-attested origin signer;
    # SPEC 7: devices[did].origin in {device, gateway}; MS: "must sign ... or may be gateway-attested". [A9]
    keys = {"k_L1": key("device", "L1")}
    m0 = msg(1000, "m0", did="L1", ep=1001, seq=0, value=1)
    r = run(trace([
        m0,
        msg(2000, "m1_rotated", did="L1", ep=1001, seq=1, prev="m0", okey="k_g1b", value=2),
        msg(3000, "attested_by_other_gw", did="L1", ep=1001, seq=2, okey="k_g2"),
        msg(3100, "gateway_attests_signing_device", did="d1", okey="k_g1", seq=5),
        msg(3200, "legacy_signed_by_device_key", did="L1", ep=1001, seq=2, okey="k_L1"),
        msg(3300, "path_not_permitted", did="L1", ep=2001, seq=0, gw="g2"),
        msg(3400, "wrong_asset", did="L1", ep=1001, seq=2, aid="a1"),
        again(m0, 3500, "m0_retry"),
    ], keys=keys))
    expect(r, {"m0": "ACCEPT IN_ORDER", "m1_rotated": "ACCEPT IN_ORDER",
               "attested_by_other_gw": "REJECT KEY_SUBJECT_MISMATCH",
               "gateway_attests_signing_device": "REJECT UNAUTHORIZED",
               "legacy_signed_by_device_key": "REJECT UNAUTHORIZED",
               "path_not_permitted": "REJECT UNAUTHORIZED",
               "wrong_asset": "REJECT UNAUTHORIZED",
               "m0_retry": "DUPLICATE RETRY"}, auth=[("L1", 1001, 0, 1), ("L1", 1001, 1, 2)])


# ------------------------------------------------------------------------------------- expiry and grace
def test_expiry_grace_and_not_before():
    # SPEC 5: "if t > K.exp: KEY_IN_GRACE if t - K.exp <= grace else QUARANTINE KEY_EXPIRED"; "t < K.nbf" rejects.
    # SPEC 6: KEY_EXPIRED is not releasable (TF: reviewer releases only four reasons).
    keys = {"k_short": key("device", "d1", exp=10_000), "k_new": key("device", "d2", nbf=30_000),
            "k_gold": key("workload", "g1", exp=100)}
    m0 = msg(10_000, "at_exp", seq=0, okey="k_short", value=1)
    r = run(trace([
        m0,
        msg(10_001, "in_grace", seq=1, okey="k_short", value=2),
        msg(15_000, "end_of_grace", seq=2, okey="k_short", value=3),
        msg(15_001, "beyond_grace", seq=3, okey="k_short", value=4),
        review(16_000, "beyond_grace"),
        review(16_001, "beyond_grace"),
        again(m0, 20_000, "copy_after_grace"),
        msg(29_999, "too_early", did="d2", okey="k_new"),
        msg(30_000, "at_nbf", did="d2", okey="k_new", value=5),
        msg(40_000, "relay_key_expired", did="d2", seq=1, okey="k_new", rkey="k_gold"),
    ], keys=keys, rotation_grace_ms=5000))
    expect(r, {"at_exp": "ACCEPT IN_ORDER", "in_grace": "ACCEPT IN_ORDER", "end_of_grace": "ACCEPT IN_ORDER",
               "beyond_grace": "QUARANTINE KEY_EXPIRED", "copy_after_grace": "QUARANTINE KEY_EXPIRED",
               "too_early": "REJECT KEY_NOT_YET_VALID", "at_nbf": "ACCEPT IN_ORDER",
               "relay_key_expired": "QUARANTINE KEY_EXPIRED"},
           reviews=["REFUSED", "REFUSED"],
           auth=[("d1", 1, 0, 1), ("d1", 1, 1, 2), ("d1", 1, 2, 3), ("d2", 1, 0, 5)])


# -------------------------------------------------------------------------------------------- revocation
def test_revocation_without_compromise_time():
    # SPEC 6 REV-1; REV-2 only "if the revocation carries t_comp".  Events at equal t are processed in order.
    m0 = msg(1000, "m0", seq=0, value=1)
    r = run(trace([
        m0,
        msg(2000, "same_t_before_revoke", seq=1, prev="m0", value=2),
        revoke(2000, "k_d1"),
        msg(2000, "same_t_after_revoke", seq=2),
        msg(3000, "live", seq=3),
        msg(3000, "buffered", seq=4, mode="buffered", ts=1500),   # stamped before t_rev = 2000
        review(4000, "buffered"),   # discretionary "obs.ts < t_comp" cannot hold without a t_comp [A3]
        review(4100, "buffered"),   # the failed release closed the case [A4]
    ]))
    expect(r, {"m0": "ACCEPT IN_ORDER", "same_t_before_revoke": "ACCEPT IN_ORDER",
               "same_t_after_revoke": "REJECT REVOKED", "live": "REJECT REVOKED",
               "buffered": "QUARANTINE REVOKED_BUFFERED"},
           reviews=["REFUSED", "NO_CASE"], auth=[("d1", 1, 0, 1), ("d1", 1, 1, 2)])


def test_revocation_with_compromise_time_taints_by_commit_time():
    # SPEC 6 REV-2: COMMITTED slots of origin key K with verifier commit time >= t_comp are TAINTED (not ts).
    m0 = msg(1000, "m0", seq=0, value=1)
    m1 = msg(5000, "m1_old_ts", seq=1, prev="m0", ts=100, value=2)   # commit time exactly t_comp
    other = msg(6000, "other_device", did="d2", value=4)
    m2 = msg(9000, "m2", seq=2, prev="m1_old_ts", value=3)
    r = run(trace([
        m0, m1, other, m2,
        revoke(10_000, "k_d1", t_comp=5000),
        msg(11_000, "live_after", seq=3),
        msg(11_000, "buffered_after", seq=4, mode="buffered", ts=10),
    ]))
    expect(r, {"m0": "ACCEPT IN_ORDER", "m1_old_ts": "ACCEPT IN_ORDER", "other_device": "ACCEPT IN_ORDER",
               "m2": "ACCEPT IN_ORDER", "live_after": "REJECT REVOKED",
               "buffered_after": "QUARANTINE REVOKED_BUFFERED"},
           auth=[("d1", 1, 0, 1), ("d2", 1, 0, 4)])


def test_relay_key_compromise_taints_only_gateway_attested():
    # SPEC 6: "Device-signed observations merely relayed by a compromised workload are not tainted".
    r = run(trace([
        msg(1000, "legacy_early", did="L1", ep=1001, seq=0, value=10),
        msg(6000, "device_via_g1", did="d1", value=11),
        msg(6000, "legacy_late", did="L1", ep=1001, seq=1, prev="legacy_early", value=12),
        revoke(10_000, "k_g1", t_comp=5000),
    ]))
    expect(r, {"legacy_early": "ACCEPT IN_ORDER", "device_via_g1": "ACCEPT IN_ORDER",
               "legacy_late": "ACCEPT IN_ORDER"}, auth=[("L1", 1001, 0, 10), ("d1", 1, 0, 11)])


def test_revised_revocation_records():
    # SPEC 6: "a revised record can only make t_comp earlier (conservative merge) ... re-runs the taint selector".
    base = [msg(1000, "m0", seq=0, value=1), msg(5000, "m1", seq=1, prev="m0", value=2),
            msg(9000, "m2", seq=2, prev="m1", value=3)]
    all3 = [("d1", 1, 0, 1), ("d1", 1, 1, 2), ("d1", 1, 2, 3)]
    steps = [revoke(10_000, "k_d1"), revoke(11_000, "k_d1", 8000), revoke(12_000, "k_d1", 9999),
             revoke(13_000, "k_d1", 4000), revoke(14_000, "k_d1")]
    for count, want in [(1, all3), (2, all3[:2]), (3, all3[:2]), (4, all3[:1]), (5, all3[:1])]:
        expect(run(trace(base + steps[:count])), auth=want)


def test_revoked_buffered_reject_policy():
    # SPEC 12: on_revoked_buffered "quarantine | or reject".
    r = run(trace([revoke(1000, "k_d1", 500), msg(2000, "buffered", mode="buffered", ts=100), review(3000, "buffered")],
                  on_revoked_buffered="reject"))
    expect(r, {"buffered": "REJECT REVOKED"}, reviews=["NO_CASE"], auth=[])


# ----------------------------------------------------------------------------------------- reviewed release
def test_release_discretionary():
    # SPEC 6: "discretionary ... obs.ts < t_comp".  A released slot commits after t_comp but is exempt from taint.
    r = run(trace([
        revoke(3000, "k_d1", t_comp=2000),
        msg(3500, "ts_before_t_comp", seq=0, ts=1999, mode="buffered", value=1),
        msg(3500, "ts_at_t_comp", seq=1, ts=2000, mode="buffered", value=2),
        review(4000, "ts_before_t_comp"),
        review(4001, "ts_at_t_comp"),
        review(4002, "ts_before_t_comp"),
        review(4003, "ts_at_t_comp"),
    ]))
    expect(r, {"ts_before_t_comp": "QUARANTINE REVOKED_BUFFERED", "ts_at_t_comp": "QUARANTINE REVOKED_BUFFERED"},
           reviews=["RELEASED", "REFUSED", "NO_CASE", "NO_CASE"], auth=[("d1", 1, 0, 1)])


def test_release_none():
    # SPEC 6: "policy none (never)".
    r = run(trace([revoke(3000, "k_d1", t_comp=2000), msg(3500, "m", ts=100, mode="buffered"), review(4000, "m")],
                  release="none"))
    expect(r, {"m": "QUARANTINE REVOKED_BUFFERED"}, reviews=["REFUSED"], auth=[])


def test_release_then_taint_by_revised_record():
    # SPEC 6: exempt "only while RELEASE_EVIDENCE_OK still holds under the current revocation record".
    base = [revoke(3000, "k_d1", t_comp=2000), msg(3500, "m", ts=1999, mode="buffered", value=1), review(4000, "m")]
    kept = [("d1", 1, 0, 1)]
    expect(run(trace(base)), reviews=["RELEASED"], auth=kept)
    expect(run(trace(base + [revoke(5000, "k_d1", 2000)])), auth=kept)
    expect(run(trace(base + [revoke(5000, "k_d1", 2500)])), auth=kept)   # cannot move t_comp later
    expect(run(trace(base + [revoke(5000, "k_d1")])), auth=kept)         # cannot erase t_comp
    expect(run(trace(base + [revoke(5000, "k_d1", 1999)])), auth=[])     # ts 1999 is not < 1999


def test_release_needs_every_revoked_key():
    # SPEC 5: the waiver condition is evaluated "for K in {K_o, K_w}" against revocation(K).
    def scenario(relay_t_comp):
        return run(trace([revoke(6000, "k_d1", 5000), revoke(6000, "k_g1", relay_t_comp),
                          msg(6500, "m", ts=3000, mode="buffered"), review(7000, "m")]))
    expect(scenario(1000), {"m": "QUARANTINE REVOKED_BUFFERED"}, reviews=["REFUSED"], auth=[])
    expect(scenario(4000), {"m": "QUARANTINE REVOKED_BUFFERED"}, reviews=["RELEASED"], auth=[("d1", 1, 0, 1)])


def test_release_still_applies_expiry():
    # SPEC 6: "every other check applies" - the relay key may have left its rotation grace by review time.
    keys = {"k_gs": key("workload", "g1", exp=5000)}

    def scenario(review_t):
        return run(trace([revoke(4200, "k_d1", 4000), msg(4500, "m", ts=3000, rkey="k_gs", mode="buffered"),
                          review(review_t, "m")], keys=keys, rotation_grace_ms=1000))
    expect(scenario(6000), {"m": "QUARANTINE REVOKED_BUFFERED"}, reviews=["RELEASED"], auth=[("d1", 1, 0, 1)])
    expect(scenario(7000), {"m": "QUARANTINE REVOKED_BUFFERED"}, reviews=["REFUSED"], auth=[])


def test_release_stale_ts_and_release_failed_on_conflict():
    # SPEC 6: a release waives only the case reason; "If the re-run returns CONFLICT ... RELEASE_FAILED; nothing
    # becomes authoritative" and the slot is or becomes CONTESTED.
    m0 = msg(100_000, "m0", seq=0, value=1)
    r = run(trace([
        m0,
        msg(101_000, "old1", seq=1, prev="m0", ts=1000, value=2),
        review(101_500, "old1"),
        msg(102_000, "old0_conflicting", seq=0, ts=2000, value=5),
        review(102_500, "old0_conflicting"),
        review(103_000, "old0_conflicting"),
        again(m0, 103_500, "m0_again"),
    ], h_max_ms=10_000))
    expect(r, {"m0": "ACCEPT IN_ORDER", "old1": "QUARANTINE STALE_TS", "old0_conflicting": "QUARANTINE STALE_TS",
               "m0_again": "DUPLICATE SUSPECTED_REPLAY"},
           reviews=["RELEASED", "REFUSED", "NO_CASE"], auth=[("d1", 1, 1, 2)])


def test_non_releasable_reasons():
    # TF: "The reviewer may release STALE_TS, STALE_SLOT, STALE_EPOCH and REVOKED_BUFFERED cases only."
    future = msg(10_000, "future", ts=1_000_000, value=1)
    r = run(trace([
        future,
        msg(10_000, "jump", seq=200_000, value=2),
        review(11_000, "future"),
        review(11_000, "jump"),
        again(future, 1_000_000, "future_again"),   # ordinary admission once it is no longer in the future
        review(1_000_001, "future"),
    ]))
    expect(r, {"future": "QUARANTINE FUTURE_TS", "jump": "QUARANTINE SEQ_JUMP", "future_again": "ACCEPT IN_ORDER"},
           reviews=["REFUSED", "REFUSED", "REFUSED"], auth=[("d1", 1, 0, 1)])


def test_review_without_case():
    r = run(trace([msg(1000, "accepted"), msg(1000, "rejected", seq=1, tamper="binding"),
                   review(2000, "accepted"), review(2000, "rejected")]))
    expect(r, {"accepted": "ACCEPT IN_ORDER", "rejected": "REJECT BINDING_MISMATCH"},
           reviews=["NO_CASE", "NO_CASE"], auth=[("d1", 1, 0, 1)])


def test_one_case_per_message_bytes():
    # TF: "identical statement and relay fields give identical message bytes"; "at most one quarantine case per
    # distinct message bytes"; ordinary admission never waives REVOKED_BUFFERED.
    a = msg(2000, "a", ts=500, mode="buffered", value=1)
    r = run(trace([
        revoke(1000, "k_d1", 900),
        a,
        again(a, 2100, "b"),
        review(2200, "b"),                 # acts on the case opened by "a"
        again(a, 2300, "c"),
        review(2400, "c"),                 # same bytes: no second case [A4]
    ]))
    expect(r, {"a": "QUARANTINE REVOKED_BUFFERED", "b": "QUARANTINE REVOKED_BUFFERED",
               "c": "QUARANTINE REVOKED_BUFFERED"}, reviews=["RELEASED", "NO_CASE"], auth=[("d1", 1, 0, 1)])


# ---------------------------------------------------------------------------------------- policy changes
def test_policy_change_while_quarantined():
    # MS: the decision uses "the policy version in force at verifier time t", here the release time.
    r = run(trace([
        msg(100_000, "m", ts=1000, value=1),
        policy(101_000, "g1", []),
        review(102_000, "m"),              # PDP denies on the re-run -> release failed, case closed [A4]
        policy(103_000, "g1", ["d1"]),
        review(104_000, "m"),
        msg(105_000, "after_restore", seq=1, value=2),
    ], h_max_ms=10_000))
    expect(r, {"m": "QUARANTINE STALE_TS", "after_restore": "ACCEPT AHEAD"},
           reviews=["REFUSED", "NO_CASE"], auth=[("d1", 1, 1, 2)])


def test_policy_in_force_at_release_time():
    # REVOKED_BUFFERED is decided before the PDP, so an unauthorized path can be quarantined; the release then
    # uses the new policy.  A later policy change does not touch committed data.
    r = run(trace([
        revoke(1000, "k_d2", 900),
        msg(2000, "m", did="d2", gw="g2", ts=500, mode="buffered", value=1),
        policy(2500, "g2", ["d1", "d2"]),
        review(3000, "m"),
        policy(3500, "g2", []),
        msg(4000, "after_removal", did="d1", gw="g2"),
    ]))
    expect(r, {"m": "QUARANTINE REVOKED_BUFFERED", "after_removal": "REJECT UNAUTHORIZED"},
           reviews=["RELEASED"], auth=[("d2", 1, 0, 1)])


# ------------------------------------------------------------------------------- gap closure, stale slots
def test_gap_closure_happens_on_one_second_ticks():
    # "gap age > gap_close_ms" is evaluated at one-second ticks (multiples of 1000 ms [A7]) up to the event time.
    def scenario(t_open, t_fill):
        return run(trace([msg(1000, "m0", seq=0, value=1),
                          msg(t_open, "m2", seq=2, prev="m1", ts=1300, value=3),
                          msg(t_fill, "m1", seq=1, prev="m0", ts=1200, value=2)], gap_close_ms=10_000))
    for t_open, t_fill, closed in [(1500, 11_999, False), (1500, 12_000, True),
                                   (2000, 12_999, False), (2000, 13_000, True)]:
        want_m1 = "QUARANTINE STALE_SLOT" if closed else "ACCEPT LATE"
        want_auth = [("d1", 1, 0, 1), ("d1", 1, 2, 3)] + ([] if closed else [("d1", 1, 1, 2)])
        expect(scenario(t_open, t_fill), {"m0": "ACCEPT IN_ORDER", "m2": "ACCEPT AHEAD", "m1": want_m1},
               auth=want_auth)


def test_stale_slot_release():
    # SM: "LOST -> COMMITTED/CONTESTED only by authorized release".
    m0 = msg(1000, "m0", seq=0, value=1)
    m2 = msg(1500, "m2", seq=2, prev="m1", ts=1300, value=3)
    m1 = msg(20_000, "m1", seq=1, prev="m0", ts=1200, value=2)
    r = run(trace([m0, m2, m1, review(21_000, "m1")], gap_close_ms=10_000))
    expect(r, {"m0": "ACCEPT IN_ORDER", "m2": "ACCEPT AHEAD", "m1": "QUARANTINE STALE_SLOT"},
           reviews=["RELEASED"], auth=[("d1", 1, 0, 1), ("d1", 1, 1, 2), ("d1", 1, 2, 3)])

    # A release of contradicting content fails, leaves the slot CONTESTED (no longer LOST), and the genuine
    # version arriving later is then an equivocation.
    bad = msg(20_000, "bad", seq=1, prev="m0", ts=1200, value=9)
    r = run(trace([m0, m2, bad, review(21_000, "bad"), again(m1, 22_000, "m1")], gap_close_ms=10_000))
    expect(r, {"m0": "ACCEPT IN_ORDER", "m2": "ACCEPT AHEAD", "bad": "QUARANTINE STALE_SLOT",
               "m1": "CONFLICT EQUIVOCATION"},
           reviews=["REFUSED"], auth=[("d1", 1, 0, 1), ("d1", 1, 2, 3)])


def test_gap_below_first_sequence_of_an_epoch():
    # Sequences start at 0 (SPEC 4: "seq <- 0" on boot), so 0..1 are missing when an epoch starts at 2. [A6]
    r = run(trace([msg(1000, "s2", ep=5, seq=2, value=1), msg(20_000, "s0", ep=5, seq=0, ts=900, value=2)],
                  gap_close_ms=10_000))
    expect(r, {"s2": "ACCEPT AHEAD", "s0": "QUARANTINE STALE_SLOT"}, auth=[("d1", 5, 2, 1)])


def test_release_applies_the_other_history_and_freshness_checks():
    params = dict(gap_close_ms=10_000, h_max_ms=50_000)
    m0 = msg(1000, "m0", seq=0, value=1)
    m2 = msg(1500, "m2", seq=2, prev="m1", ts=1300, value=3)
    kept = [("d1", 1, 0, 1), ("d1", 1, 2, 3)]
    # STALE_SLOT case, but too old by review time -> STALE_TS on the re-run.
    r = run(trace([m0, m2, msg(40_000, "m1", seq=1, prev="m0", ts=1200), review(60_000, "m1")], **params))
    expect(r, {"m0": "ACCEPT IN_ORDER", "m2": "ACCEPT AHEAD", "m1": "QUARANTINE STALE_SLOT"},
           reviews=["REFUSED"], auth=kept)
    # Arrives beyond the horizon: freshness precedes Rule L, so the case is STALE_TS; the re-run then hits the
    # LOST slot.
    r = run(trace([m0, m2, msg(60_000, "m1", seq=1, prev="m0", ts=1200), review(61_000, "m1")], **params))
    expect(r, {"m0": "ACCEPT IN_ORDER", "m2": "ACCEPT AHEAD", "m1": "QUARANTINE STALE_TS"},
           reviews=["REFUSED"], auth=kept)


# ------------------------------------------------------------------------------- stale epochs, seq jumps
def test_stale_epochs():
    # SPEC 5.1: "if ep < max_ep(did) and t - open_time(max_ep) > epoch_drain: STALE_EPOCH" (newest epoch only).
    e1s0 = msg(1000, "e1s0", ep=1, seq=0, value=1)
    r = run(trace([
        e1s0,
        msg(2000, "e2s0", ep=2, seq=0, value=2),
        msg(12_000, "e1s1", ep=1, seq=1, prev="e1s0", value=3),
        msg(12_001, "e1s2", ep=1, seq=2, prev="e1s1", value=4),
        review(13_000, "e1s2"),
        again(e1s0, 20_000, "e1s0_dup"),                        # duplicate check precedes the epoch check
        msg(20_000, "d2_old_epoch_number", did="d2", ep=0, value=5),  # epochs are per producer
        msg(30_000, "e3s0", ep=3, seq=0, value=6),
        msg(35_000, "e1s3", ep=1, seq=3, prev="e1s2", value=7),  # within drain of the NEWEST epoch
        msg(40_001, "e1s4", ep=1, seq=4, prev="e1s3", value=8),
        msg(40_001, "e2s1", ep=2, seq=1, prev="e2s0", value=9),
    ], epoch_drain_ms=10_000))
    expect(r, {"e1s0": "ACCEPT IN_ORDER", "e2s0": "ACCEPT IN_ORDER", "e1s1": "ACCEPT IN_ORDER",
               "e1s2": "QUARANTINE STALE_EPOCH", "e1s0_dup": "DUPLICATE RETRY",
               "d2_old_epoch_number": "ACCEPT IN_ORDER", "e3s0": "ACCEPT IN_ORDER", "e1s3": "ACCEPT IN_ORDER",
               "e1s4": "QUARANTINE STALE_EPOCH", "e2s1": "QUARANTINE STALE_EPOCH"},
           reviews=["RELEASED"],
           auth=[("d1", 1, 0, 1), ("d1", 1, 1, 3), ("d1", 1, 2, 4), ("d1", 1, 3, 7), ("d1", 2, 0, 2),
                 ("d1", 3, 0, 6), ("d2", 0, 0, 5)])


def test_sequence_jumps():
    # SPEC 5.1: "if seq > hw(did, ep) + max_seq_jump: SEQ_JUMP"; hw of an empty stream taken as -1 [A6].
    j30 = msg(1003, "j30", seq=30, value=30)
    r = run(trace([
        msg(1000, "j10", seq=10, value=10),
        msg(1001, "j9", seq=9, value=9),
        msg(1002, "j19", seq=19, value=19),
        j30,
        msg(1004, "j29", seq=29, value=29),     # the quarantined seq 30 did not raise hw
        review(1005, "j30"),
        again(j30, 1006, "j30_again"),
    ], max_seq_jump=10))
    expect(r, {"j10": "QUARANTINE SEQ_JUMP", "j9": "ACCEPT AHEAD", "j19": "ACCEPT AHEAD",
               "j30": "QUARANTINE SEQ_JUMP", "j29": "ACCEPT AHEAD", "j30_again": "ACCEPT IN_ORDER"},
           reviews=["REFUSED"],
           auth=[("d1", 1, 9, 9), ("d1", 1, 19, 19), ("d1", 1, 29, 29), ("d1", 1, 30, 30)])


# ------------------------------------------------------------------------------------------------- taint
def test_tainted_slot_is_not_rescued_by_releasing_a_redelivery():
    # The slot was committed by ORDINARY admission after t_comp, so it is tainted by commit time.  A buffered
    # redelivery can be quarantined and reviewed, but it only reaches DUPLICATE; the taint stays. [A5]
    m = msg(5000, "m", ts=100, value=1)
    r = run(trace([m, revoke(10_000, "k_d1", 3000), again(m, 11_000, "redelivery", mode="buffered"),
                   review(12_000, "redelivery")]))
    expect(r, {"m": "ACCEPT IN_ORDER", "redelivery": "QUARANTINE REVOKED_BUFFERED"},
           reviews=["REFUSED"], auth=[])


def test_contested_evidence_survives_taint_of_the_successor():
    # Taint flags authority only; the implied digest asserted by a tainted successor stays in I(e).
    ghost = msg(500, "ghost", seq=0, value=7, tamper="origin_sig")
    r = run(trace([ghost, msg(1000, "m0", seq=0, value=1), msg(5000, "m1", seq=1, prev="ghost", value=2),
                   revoke(9000, "k_d1", 4000)]))
    expect(r, {"ghost": "REJECT INTEGRITY_OBS", "m0": "ACCEPT IN_ORDER", "m1": "ACCEPT IN_ORDER"}, auth=[])


# ------------------------------------------------- added after mutation testing showed missing coverage
def test_revision_cannot_relax_release_evidence():
    # SPEC 6: "a revised record can only make t_comp earlier".  Taint flags hide this; a later release shows it.
    r = run(trace([revoke(3000, "k_d1", 2000), revoke(3001, "k_d1", 2500),
                   msg(3500, "m", ts=2200, mode="buffered"), review(4000, "m")]))
    expect(r, {"m": "QUARANTINE REVOKED_BUFFERED"}, reviews=["REFUSED"], auth=[])
    r = run(trace([revoke(3000, "k_d1", 2000), revoke(3001, "k_d1"),
                   msg(3500, "m", ts=1999, mode="buffered", value=1), review(4000, "m")]))
    expect(r, {"m": "QUARANTINE REVOKED_BUFFERED"}, reviews=["RELEASED"], auth=[("d1", 1, 0, 1)])


def test_case_keeps_its_first_reason():
    # MS: "only the original quarantine reason waived"; TF: one case per bytes. [A4]
    early = msg(10_000, "early", ts=1_000_000)
    r = run(trace([early, again(early, 5_000_000, "much_later"), review(5_000_001, "much_later")]))
    expect(r, {"early": "QUARANTINE FUTURE_TS", "much_later": "QUARANTINE STALE_TS"}, reviews=["REFUSED"], auth=[])


def test_one_key_both_revoked_and_expired():
    # SPEC 5: for each key, revocation is checked before expiry; a waiver does not waive the expiry check.
    keys = {"k_s": key("device", "d1", exp=1000)}
    r = run(trace([revoke(5000, "k_s", 4000), msg(5000, "live", okey="k_s"),
                   msg(5000, "buffered", seq=1, okey="k_s", ts=500, mode="buffered"), review(6000, "buffered")],
                  keys=keys, rotation_grace_ms=1000))
    expect(r, {"live": "REJECT REVOKED", "buffered": "QUARANTINE REVOKED_BUFFERED"}, reviews=["REFUSED"], auth=[])


def test_numbers_outside_the_protocol_ranges():
    # SPEC 3.1 "int >= 0"; SPEC 3.3 "integers within ±2^53".
    big = 2 ** 53 + 2
    r = run(trace([msg(1000, "neg_ep", ep=-1), msg(1000, "big_seq", seq=big), msg(1000, "big_ts", ts=big),
                   msg(1000, "big_value", value=big), msg(1000, "limit_value", value=2 ** 53)]))
    expect(r, {"neg_ep": "REJECT MALFORMED", "big_seq": "REJECT MALFORMED", "big_ts": "REJECT MALFORMED",
               "big_value": "REJECT MALFORMED", "limit_value": "ACCEPT IN_ORDER"}, auth=[("d1", 1, 0, 2 ** 53)])


# ------------------------------------------------- property checks (not single hand-derived expectations)
def test_rule_l_convergence_against_a_set_computation():
    # MS / I9: for a fixed admitted evidence set the final state does not depend on delivery order, and a slot
    # is authoritative iff V(e) is non-empty and V(e) u I(e) holds exactly one digest.  Contents are unique per
    # message here, so message ids can stand in for digests.
    rng = random.Random(7)
    for round_number in range(300):
        events = []
        ids_by_seq = {}
        for n in range(rng.randint(2, 12)):
            seq = rng.randint(0, 4)
            prev = None
            if seq > 0 and ids_by_seq.get(seq - 1) and rng.random() < 0.85:
                prev = rng.choice(ids_by_seq[seq - 1])
            tamper = "binding" if rng.random() < 0.15 else None
            mid = "s%d" % n
            events.append(msg(1000, mid, seq=seq, prev=prev, value=100 + n, ts=1000, tamper=tamper))
            ids_by_seq.setdefault(seq, []).append(mid)
        admitted = [e for e in events if e["tamper"] is None]
        want = []
        for seq in range(5):
            versions = {e["id"] for e in admitted if e["seq"] == seq}
            implied = {e["prev_msg"] for e in admitted if e["seq"] == seq + 1 and e["prev_msg"] is not None}
            if versions and len(versions | implied) == 1:
                value = next(e["value"] for e in admitted if e["id"] in versions)
                want.append(["d1", 1, seq, value])
        for _ in range(4):
            shuffled = [dict(e) for e in events]
            rng.shuffle(shuffled)
            for offset, event in enumerate(shuffled):
                event["t"] = 1000 + offset
            got = run(trace(shuffled))["authoritative"]
            assert got == want, "round %d: order %s gives %s, set computation gives %s" % (
                round_number, [e["id"] for e in shuffled], got, want)


def test_long_prev_chain_delivered_in_reverse():
    n = 3000
    events = [msg(1000 + i, "c%d" % (n - 1 - i), seq=n - 1 - i, prev=("c%d" % (n - 2 - i)) if n - 1 - i else None,
                  value=n - 1 - i, ts=1000) for i in range(n)]
    result = run(trace(events))
    assert set(result["dispositions"].values()) == {"ACCEPT"}
    assert result["authoritative"] == [["d1", 1, k, k] for k in range(n)]


def test_random_traces_keep_the_invariants():
    # SM invariants I3/I4: two admitted contents for one identity are never authoritative; every authoritative
    # row comes from an admitted message; determinism (I10).
    rng = random.Random(11)
    keys = {"k_x": key("device", "d1", exp=20_000), "k_gx": key("workload", "g1", exp=25_000)}
    for round_number in range(400):
        events, ids, t = [], [], 1000
        for n in range(rng.randint(5, 30)):
            t += rng.choice([0, 1, 500, 1000, 4000, 12_000])
            roll = rng.random()
            if roll < 0.62 or not ids:
                did = rng.choice(["d1", "d2", "L1"])
                gw = rng.choice(["g1", "g1", "g2"])
                okey = None
                rkey = None
                if did == "d1" and rng.random() < 0.2:
                    okey = "k_x"
                if gw == "g1" and rng.random() < 0.15:
                    rkey = "k_gx"
                seq = rng.choice([0, 0, 1, 1, 2, 3, 9])
                event = msg(t, "m%d" % n, did=did, gw=gw, okey=okey, rkey=rkey, seq=seq, ep=rng.choice([1, 1, 2]),
                            prev=rng.choice(ids) if ids and rng.random() < 0.5 else None,
                            value=rng.choice([1, 2]), ts=max(0, t - rng.choice([0, 0, 3000, 9000, -9000])),
                            mode=rng.choice(["live", "buffered"]),
                            tamper=rng.choice([None] * 12 + ["binding", "relay_sig", "origin_sig"]))
                events.append(event)
                ids.append(event["id"])
            elif roll < 0.72:
                source = rng.choice([e for e in events if e["type"] == "msg"])
                events.append(again(source, t, "m%d" % n))
                ids.append("m%d" % n)
            elif roll < 0.80:
                events.append(revoke(t, rng.choice(["k_d1", "k_d2", "k_g1", "k_g2", "k_x"]),
                                     rng.choice([None, t, max(0, t - 8000), 0])))
            elif roll < 0.86:
                events.append(policy(t, rng.choice(["g1", "g2"]), rng.sample(["d1", "d2", "L1"], rng.randint(0, 3))))
            else:
                events.append(review(t, rng.choice(ids)))
        tr = trace(events, keys=keys, release=rng.choice(["discretionary", "none"]), h_max_ms=8000,
                   rotation_grace_ms=4000, max_seq_jump=5, epoch_drain_ms=6000, gap_close_ms=5000,
                   retry_window_ms=2000, on_revoked_buffered=rng.choice(["quarantine", "quarantine", "reject"]))
        first = run(copy.deepcopy(tr))
        assert first == run(tr), "round %d: not deterministic" % round_number
        messages = {e["id"]: e for e in events if e["type"] == "msg"}
        assert set(first["dispositions"]) == set(messages) == set(first["reasons"])
        admitted = [messages[i] for i, d in first["dispositions"].items() if d in ("ACCEPT", "CONFLICT")]
        admitted += [messages[events[int(i)]["message"]] for i, o in first["reviews"].items() if o == "RELEASED"]

        def statement(m):  # the test's own notion of "same signed content", independent of the oracle's digest
            previous = None if m["prev_msg"] is None else statement(messages[m["prev_msg"]])
            return (m["did"], m["aid"], m["ep"], m["seq"], m["ts"], m["value"], m["origin_key"], previous)
        for did, ep, seq, value in first["authoritative"]:
            here = [m for m in admitted if (m["did"], m["ep"], m["seq"]) == (did, ep, seq)]
            assert here and any(m["value"] == value for m in here), "round %d: unexplained row" % round_number
            assert len({statement(m) for m in here}) == 1, "round %d: two contents authoritative" % round_number


def main():
    tests = [(name, fn) for name, fn in globals().items() if name.startswith("test_") and callable(fn)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print("PASS  " + name)
        except AssertionError as problem:
            failed += 1
            print("FAIL  " + name + "\n      " + str(problem))
        except Exception:
            failed += 1
            print("ERROR " + name + "\n" + traceback.format_exc())
    print("%d tests, %d passed, %d failed" % (len(tests), len(tests) - failed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
