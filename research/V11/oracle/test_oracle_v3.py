"""Focused tests of spec_oracle_v3.py: what specification 1.1 changes (the tests of test_oracle_v2.py, run against
the version 3 oracle) and the reviewer-credential rule of correction AUD-14 (SPEC 6), which is the only addition.

Expected values come from PROTOCOL_SPECIFICATION.md 1.1 (SPEC), STATE_MACHINE.md (SM) and TRACE_FORMAT.md (TF), not
from running the oracle.  "[An]" marks an expectation that depends on the reading chosen in item An of
AMBIGUITIES.md.  The trace builders and the version 1 scenarios are those of test_oracle.py.  The last test also
compares the version 3 oracle with spec_oracle_v2.py on random traces.

Run with:  python test_oracle_v3.py     (python -I works too)
"""
import itertools
import os
import random
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))    # -I does not add the script's directory

import test_oracle as v1                                                                        # noqa: E402
from spec_oracle_v2 import run as run_v2                                                        # noqa: E402
from spec_oracle_v3 import run                                                                  # noqa: E402
from test_oracle import FOREVER, again, expect, key, msg, review, revoke, trace                 # noqa: E402


# ------------------------------------------------------------------------------- every pair of key states
def test_every_pair_of_key_states():
    # SPEC 5: validity start of both keys, then revocation of both, then expiry of both.  SPEC 6: a release waives
    # only the case reason, so expiry still applies, and it is never waived itself.
    T = 100_000
    # state of one key when the message is received at T: (nbf, exp, revoked); rotation grace is 5000
    states = {"ok": (0, FOREVER, False), "in_grace": (0, T - 1000, False), "expired": (0, T - 6000, False),
              "revoked": (0, FOREVER, True), "revoked+expired": (0, T - 6000, True),
              "early": (T + 1000, FOREVER, False), "early+revoked": (T + 1000, FOREVER, True)}
    row, none = [("d1", 1, 0, 1)], ["NO_CASE", "NO_CASE"]
    problems = []
    for origin, relay, mode in itertools.product(states, states, ("live", "buffered")):
        keys = {"k_o": key("device", "d1", *states[origin][:2]), "k_w": key("workload", "g1", *states[relay][:2])}
        events = [revoke(T - 2000, kid, T - 2500)
                  for kid, state in (("k_o", origin), ("k_w", relay)) if states[state][2]]
        # ts < t_comp, so the discretionary release condition holds; both reviews come after every nbf.
        events += [msg(T, "m", okey="k_o", rkey="k_w", ts=T - 3000, mode=mode),
                   review(T + 2000, "m"), review(T + 2001, "m")]
        both = origin + " " + relay
        if "early" in both:
            outcome, reviews, auth = "REJECT KEY_NOT_YET_VALID", none, []
        elif "revoked" in both and mode == "live":
            outcome, reviews, auth = "REJECT REVOKED", none, []
        elif "revoked" in both:
            dead = "expired" in both                      # one executed re-run closes the case [A4]
            outcome = "QUARANTINE REVOKED_BUFFERED"
            reviews, auth = ["REFUSED" if dead else "RELEASED", "NO_CASE"], [] if dead else row
        elif "expired" in both:
            outcome, reviews, auth = "QUARANTINE KEY_EXPIRED", ["REFUSED", "REFUSED"], []       # [A16]
        else:
            outcome, reviews, auth = "ACCEPT IN_ORDER", none, row
        try:
            expect(run(trace(events, keys=keys, rotation_grace_ms=5000)), {"m": outcome}, reviews, auth)
        except AssertionError as problem:
            problems.append("origin=%s relay=%s %s: %s" % (origin, relay, mode, problem))
    assert not problems, "%d combinations, first: %s" % (len(problems), problems[0])


# ------------------------------------------------------------------------- validity start at receipt
def test_validity_start_follows_signatures_and_precedes_every_later_check():
    t = 10_000
    keys = {"k_late": key("device", "d1", nbf=50_000), "k_gold": key("workload", "g1", exp=100)}
    r = run(trace([
        msg(t, "bad_signature", okey="k_late", tamper="origin_sig"),
        msg(t, "expired_relay", okey="k_late", rkey="k_gold"),
        msg(t, "wrong_asset", okey="k_late", aid="zz"),
        msg(t, "future", okey="k_late", ts=10 ** 7),
        msg(t, "stale", okey="k_late", ts=-(10 ** 7)),
        msg(t, "sequence_jump", okey="k_late", seq=10 ** 6),
        review(60_000, "expired_relay"),
    ], keys=keys, rotation_grace_ms=1000))
    expect(r, {"bad_signature": "REJECT INTEGRITY_OBS", "expired_relay": "REJECT KEY_NOT_YET_VALID",
               "wrong_asset": "REJECT KEY_NOT_YET_VALID", "future": "REJECT KEY_NOT_YET_VALID",
               "stale": "REJECT KEY_NOT_YET_VALID", "sequence_jump": "REJECT KEY_NOT_YET_VALID"},
           reviews=["NO_CASE"], auth=[])


def test_early_statement_cannot_contest_a_committed_slot():
    # SPEC 6: "judged at receipt ... never releasable"; "a rejected statement opens no case".  Had it been
    # quarantined, a release after nbf would add it as a second version and contest the committed slot.
    r = run(trace([
        msg(1000, "committed", value=1),
        revoke(2000, "k_d1", t_comp=1500),
        msg(3000, "early_conflict", value=2, ts=900, rkey="k_late", mode="buffered"),
        review(60_000, "early_conflict"),
    ], keys={"k_late": key("workload", "g1", nbf=50_000)}))
    expect(r, {"committed": "ACCEPT IN_ORDER", "early_conflict": "REJECT KEY_NOT_YET_VALID"},
           reviews=["NO_CASE"], auth=[("d1", 1, 0, 1)])


def test_validity_start_is_judged_per_receipt():
    # [A23]: the same bytes received again at t = nbf are judged afresh ("t < K.nbf" is false there).
    first = msg(49_999, "before_nbf", ts=900, rkey="k_late", mode="buffered")
    r = run(trace([revoke(2000, "k_d1", t_comp=1500), first, review(50_000, "before_nbf"),
                   again(first, 50_000, "at_nbf"), review(50_001, "at_nbf")],
                  keys={"k_late": key("workload", "g1", nbf=50_000)}))
    expect(r, {"before_nbf": "REJECT KEY_NOT_YET_VALID", "at_nbf": "QUARANTINE REVOKED_BUFFERED"},
           reviews=["NO_CASE", "RELEASED"], auth=[("d1", 1, 0, 1)])


def test_key_revoked_before_its_validity_start():
    # SPEC 5: validity start first; afterwards the revocation observed earlier applies [A24].
    r = run(trace([revoke(1000, "k_late"), msg(2000, "before_nbf", okey="k_late"),
                   msg(60_000, "after_nbf", okey="k_late")], keys={"k_late": key("device", "d1", nbf=50_000)}))
    expect(r, {"before_nbf": "REJECT KEY_NOT_YET_VALID", "after_nbf": "REJECT REVOKED"}, auth=[])


def test_invariant_i11_on_random_traces():
    # SPEC 5 and SM I11: a receipt before a validity start is KEY_NOT_YET_VALID whatever else is true of it, and
    # every authoritative row goes back to a receipt at which both keys had reached their validity start.
    rng = random.Random(23)
    late = {"k_o8": key("device", "d1", nbf=8000), "k_o20": key("device", "d1", nbf=20_000),
            "k_w12": key("workload", "g1", nbf=12_000)}
    nbf = {kid: k["nbf"] for kid, k in dict(v1.KEYS, **late).items()}
    early_receipts = released_cases = 0
    for round_number in range(300):
        events, sent, t = [], [], 1000
        for n in range(rng.randint(5, 25)):
            t += rng.choice([0, 1000, 3000, 6000])
            roll = rng.random()
            if roll < 0.45 or not sent:     # a new statement; its value n identifies it below
                sent.append(msg(t, "m%d" % n, seq=rng.choice([0, 1, 2]), value=n,
                                ts=max(0, t - rng.choice([0, 3000, 9000])), okey=rng.choice(["k_d1", "k_o8", "k_o20"]),
                                rkey=rng.choice(["k_g1", "k_w12"]), mode=rng.choice(["live", "buffered"])))
                events.append(sent[-1])
            elif roll < 0.60:
                sent.append(again(rng.choice(sent), t, "m%d" % n))
                events.append(sent[-1])
            elif roll < 0.75:
                events.append(revoke(t, rng.choice(["k_d1", "k_g1"] + list(late)),
                                     rng.choice([None, t, max(0, t - 5000)])))
            else:
                events.append(review(t, rng.choice(sent)["id"]))
        result = run(trace(events, keys=late))
        outcome, messages = result["dispositions"], {m["id"]: m for m in sent}

        def early(m):
            return m["t"] < max(nbf[m["origin_key"]], nbf[m["relay_key"]])

        def wire(m):
            return m["value"], m["relay_key"], m["mode"]

        for m in sent:
            assert early(m) == (result["reasons"][m["id"]] == "KEY_NOT_YET_VALID"), (round_number, m["id"])
            assert not early(m) or outcome[m["id"]] == "REJECT", (round_number, m["id"])
        released = {wire(messages[events[int(i)]["message"]])
                    for i, verdict in result["reviews"].items() if verdict == "RELEASED"}
        for _, _, _, value in result["authoritative"]:
            assert any(outcome[m["id"]] == "ACCEPT" or (outcome[m["id"]] == "QUARANTINE" and wire(m) in released)
                       for m in sent if m["value"] == value and not early(m)), (round_number, value)
        early_receipts += sum(map(early, sent))
        released_cases += len(released)
    assert early_receipts and released_cases, "the random traces do not exercise the rule"


# ------------------------------------------------------------------------------- nothing else changed
def test_version_1_scenarios_differ_only_in_the_changed_order():
    # Every scenario of test_oracle.py is re-run against the 1.1 oracle.  One expectation rested on reading A10:
    # an expired origin key with a revoked relay key is now decided by the revocation (SPEC 5).
    failures, original, v1.run = {}, v1.run, run
    try:
        for name, scenario in list(vars(v1).items()):
            if name.startswith("test_") and callable(scenario):
                try:
                    scenario()
                except AssertionError as problem:
                    failures[name] = str(problem)
    finally:
        v1.run = original
    assert failures == {"test_credentials_then_policy_then_freshness":
                        "origin_expired_relay_revoked: expected QUARANTINE KEY_EXPIRED, got REJECT REVOKED"}, failures


# --------------------------------------------------------------- reviewer credential (AUD-14, SPEC 6)
# A statement stamped 1000 and received at 100_000 is older than h_max = 10_000, so it is quarantined STALE_TS, a
# releasable reason (SPEC 5: "t - obs.ts <= h_max else QUARANTINE STALE_TS"; TF).  Its release re-runs ADMIT with
# STALE_TS waived and, with valid keys, a permitted path and a free slot, ends in ACCEPT: the verdict of a decision is
# then a matter of the reviewer's credential alone.
H_MAX = 10_000
WINDOW = (200_000, 300_000)             # the reviewer's credential: nbf, exp (verifier time, ms)


def with_reviewer(tr, nbf, exp):
    """TF: the optional top-level field "reviewer": {"nbf": int, "exp": int}."""
    return dict(tr, reviewer={"nbf": nbf, "exp": exp})


def stale(mid, seq=0, value=1, t=100_000):
    return msg(t, mid, seq=seq, value=value, ts=1000)


def test_decision_inside_the_window_releases():
    # SPEC 6 (AUD-14): "accepted only while ... nbf <= t <= exp"; the release then runs as before.  The time of the
    # receipt (100_000) is outside the window and plays no part: only the time of the decision counts.
    r = run(with_reviewer(trace([stale("old"), review(250_000, "old")], h_max_ms=H_MAX), *WINDOW))
    expect(r, {"old": "QUARANTINE STALE_TS"}, reviews=["RELEASED"], auth=[("d1", 1, 0, 1)])


def test_decision_before_nbf_or_after_exp_is_refused_and_the_case_stays_open():
    # SPEC 6: "refused as INVALID_REVIEWER_CREDENTIAL: nothing is re-run, admission state is unchanged, and the case
    # stays open".  Open means that the second decision is REFUSED again, where a closed case would give NO_CASE (an
    # executed re-run closes the case [A4]); and nothing becomes authoritative.
    nbf, exp = WINDOW
    events = [stale("early", 0, 1), stale("late", 1, 2),
              review(nbf - 50_000, "early"), review(nbf - 1, "early"),
              review(exp + 1, "late"), review(exp + 50_000, "late")]
    r = run(with_reviewer(trace(events, h_max_ms=H_MAX), nbf, exp))
    expect(r, {"early": "QUARANTINE STALE_TS", "late": "QUARANTINE STALE_TS"}, reviews=["REFUSED"] * 4, auth=[])


def test_window_boundaries_are_inclusive():
    # SPEC 6: "nbf <= t <= exp, both ends inclusive".  One case per instant, so every decision is the first on its case.
    nbf, exp = WINDOW
    names = ["below_nbf", "at_nbf", "at_exp", "above_exp"]
    events = [stale(name, seq, seq + 1) for seq, name in enumerate(names)]
    events += [review(nbf - 1, "below_nbf"), review(nbf, "at_nbf"), review(exp, "at_exp"), review(exp + 1, "above_exp")]
    r = run(with_reviewer(trace(events, h_max_ms=H_MAX), nbf, exp))
    expect(r, dict.fromkeys(names, "QUARANTINE STALE_TS"), reviews=["REFUSED", "RELEASED", "RELEASED", "REFUSED"],
           auth=[("d1", 1, 1, 2), ("d1", 1, 2, 3)])


def test_windows_of_one_instant_and_inverted_windows():
    # SPEC 6: "nbf <= t <= exp" read literally.  A window of one instant admits that instant, and a window that ends
    # before it starts admits none.
    def scenario(nbf, exp):
        events = [stale("a", 0, 1), stale("b", 1, 2), stale("c", 2, 3),
                  review(249_999, "a"), review(250_000, "b"), review(250_001, "c")]
        return run(with_reviewer(trace(events, h_max_ms=H_MAX), nbf, exp))
    expect(scenario(250_000, 250_000), reviews=["REFUSED", "RELEASED", "REFUSED"], auth=[("d1", 1, 1, 2)])
    expect(scenario(300_000, 200_000), reviews=["REFUSED", "REFUSED", "REFUSED"], auth=[])


def test_no_rotation_grace_for_the_reviewer_credential():
    # SPEC 6: "no rotation grace".  The default rotation_grace_ms is an hour: a key that expired 1000 ms ago is still
    # admitted (SPEC 6 "Rotation"), a reviewer credential that expired 1 ms ago is not.
    nbf, exp = WINDOW
    events = [msg(100_000, "key_in_grace", okey="k_short", value=7), stale("a", 1, 1), stale("b", 2, 2),
              review(exp + 1, "a"), review(exp + 1_000_000, "b")]
    r = run(with_reviewer(trace(events, keys={"k_short": key("device", "d1", exp=99_000)}, h_max_ms=H_MAX), nbf, exp))
    expect(r, {"key_in_grace": "ACCEPT IN_ORDER", "a": "QUARANTINE STALE_TS", "b": "QUARANTINE STALE_TS"},
           reviews=["REFUSED", "REFUSED"], auth=[("d1", 1, 0, 7)])


def test_refused_decision_then_valid_decision_releases_the_case():
    # SPEC 6: "the case stays open and can be decided again, for example by the same reviewer once its validity start
    # has passed".  The decision that runs the re-run closes the case [A4], so the next one finds none.
    nbf, exp = WINDOW
    events = [stale("old"), review(100_001, "old"), review(nbf - 1, "old"), review(nbf, "old"), review(nbf + 1, "old")]
    r = run(with_reviewer(trace(events, h_max_ms=H_MAX), nbf, exp))
    expect(r, {"old": "QUARANTINE STALE_TS"}, reviews=["REFUSED", "REFUSED", "RELEASED", "NO_CASE"],
           auth=[("d1", 1, 0, 1)])


def test_refused_decision_re_runs_nothing():
    # SPEC 6: "nothing is re-run, admission state is unchanged".  The release of "rival" would contest the committed
    # slot (SPEC 6 "Review release": CONFLICT, RELEASE_FAILED, nothing becomes authoritative); a refused decision must
    # leave the slot as it was.
    nbf, exp = WINDOW
    base = [msg(100_000, "m0", seq=0, value=1), msg(102_000, "rival", seq=0, ts=2000, value=5)]
    want = {"m0": "ACCEPT IN_ORDER", "rival": "QUARANTINE STALE_TS"}

    def scenario(*decisions):
        return run(with_reviewer(trace(base + list(decisions), h_max_ms=H_MAX), nbf, exp))
    expect(scenario(review(250_000, "rival")), want, reviews=["REFUSED"], auth=[])                  # re-run: CONFLICT
    expect(scenario(review(150_000, "rival")), want, reviews=["REFUSED"], auth=[("d1", 1, 0, 1)])   # not re-run
    # The case stayed open, so the decision that follows once the credential is valid does run the re-run.
    expect(scenario(review(150_000, "rival"), review(nbf, "rival"), review(nbf + 1, "rival")), want,
           reviews=["REFUSED", "REFUSED", "NO_CASE"], auth=[])


def test_window_applies_whatever_the_reason_of_the_case():
    # SPEC 6: the window governs the decision, not the reason of the case.  The four releasable reasons (TF), with the
    # scenarios of test_oracle.py, each with one decision before nbf and one inside the window.
    scenarios = [   # (reason, case message, events, parameters, nbf, authoritative after the release)
        ("STALE_TS", "case", [stale("case"), review(150_000, "case"), review(250_000, "case")],
         dict(h_max_ms=H_MAX), 200_000, [("d1", 1, 0, 1)]),
        ("STALE_SLOT", "m1", [msg(1000, "m0", seq=0, value=1), msg(1500, "m2", seq=2, prev="m1", ts=1300, value=3),
                              msg(20_000, "m1", seq=1, prev="m0", ts=1200, value=2),
                              review(20_100, "m1"), review(21_000, "m1")],
         dict(gap_close_ms=10_000), 20_500, [("d1", 1, 0, 1), ("d1", 1, 1, 2), ("d1", 1, 2, 3)]),
        ("STALE_EPOCH", "e1s1", [msg(1000, "e1s0", ep=1, seq=0, value=1), msg(2000, "e2s0", ep=2, seq=0, value=2),
                                 msg(12_001, "e1s1", ep=1, seq=1, prev="e1s0", value=3),
                                 review(12_500, "e1s1"), review(13_000, "e1s1")],
         dict(epoch_drain_ms=10_000), 12_800, [("d1", 1, 0, 1), ("d1", 1, 1, 3), ("d1", 2, 0, 2)]),
        ("REVOKED_BUFFERED", "m", [revoke(3000, "k_d1", t_comp=2000),
                                   msg(3500, "m", ts=1999, mode="buffered", value=1),
                                   review(3600, "m"), review(4000, "m")],
         {}, 3800, [("d1", 1, 0, 1)]),
    ]
    for reason, case, events, params, nbf, auth in scenarios:
        r = run(with_reviewer(trace(events, **params), nbf, FOREVER))
        assert (r["dispositions"][case], r["reasons"][case]) == ("QUARANTINE", reason), reason
        try:
            expect(r, reviews=["REFUSED", "RELEASED"], auth=auth)
        except AssertionError as problem:
            raise AssertionError("%s: %s" % (reason, problem))


def test_decision_outside_the_window_for_a_message_without_an_open_case_is_no_case():
    # TF: the reviewer "releases the open quarantine case (if any)"; the lookup comes first [A25].  No case at all
    # (accepted, rejected), and a case that an earlier decision closed, are NO_CASE at any time.  The one message with
    # an open case is REFUSED outside the window, for contrast.
    nbf, exp = WINDOW
    events = [msg(1000, "accepted", seq=0, value=1), msg(1000, "rejected", seq=1, tamper="binding"), stale("old", 2, 3),
              review(nbf - 50_000, "accepted"), review(nbf - 49_999, "rejected"), review(nbf - 1, "old"),
              review(250_000, "old"),
              review(exp + 1, "old"), review(exp + 2, "accepted"), review(exp + 3, "rejected")]
    r = run(with_reviewer(trace(events, h_max_ms=H_MAX), nbf, exp))
    expect(r, {"accepted": "ACCEPT IN_ORDER", "rejected": "REJECT BINDING_MISMATCH", "old": "QUARANTINE STALE_TS"},
           reviews=["NO_CASE", "NO_CASE", "REFUSED", "RELEASED", "NO_CASE", "NO_CASE", "NO_CASE"],
           auth=[("d1", 1, 0, 1), ("d1", 1, 2, 3)])


def test_trace_without_reviewer_behaves_as_before():
    # TF: "reviewer" is optional and "absent = valid throughout": a decision is accepted at any time.  An explicit
    # null is read as absent [A28]; a window that spans the whole timeline gives the same output.
    base = trace([stale("a", 0, 1), stale("b", 1, 2), review(100_001, "a"), review(900_000_000_000, "b")],
                 h_max_ms=H_MAX)
    variants = (("absent", base), ("null", dict(base, reviewer=None)), ("0..FOREVER", with_reviewer(base, 0, FOREVER)))
    for name, tr in variants:
        try:
            expect(run(tr), {"a": "QUARANTINE STALE_TS", "b": "QUARANTINE STALE_TS"}, reviews=["RELEASED", "RELEASED"],
                   auth=[("d1", 1, 0, 1), ("d1", 1, 1, 2)])
        except AssertionError as problem:
            raise AssertionError("reviewer %s: %s" % (name, problem))


RANDOM_PARAMS = dict(h_max_ms=4000, rotation_grace_ms=4000, max_seq_jump=5, epoch_drain_ms=6000, gap_close_ms=5000,
                     retry_window_ms=2000)


def random_events(rng):
    """Receipts (many of them quarantined), redeliveries, revocations and decisions, at times that repeat."""
    events, sent, t = [], [], 1000
    for n in range(rng.randint(6, 30)):
        t += rng.choice([0, 500, 1000, 3000, 6000, 12_000])
        roll = rng.random()
        if roll < 0.40 or not sent:
            sent.append(msg(t, "m%d" % n, seq=rng.choice([0, 1, 2, 3, 9]), ep=rng.choice([1, 1, 2]), value=n,
                            ts=max(0, t - rng.choice([0, 0, 2000, 9000, 15_000])),
                            mode=rng.choice(["live", "buffered"]),
                            prev=rng.choice(sent)["id"] if sent and rng.random() < 0.4 else None))
            events.append(sent[-1])
        elif roll < 0.52:
            sent.append(again(rng.choice(sent), t, "m%d" % n))
            events.append(sent[-1])
        elif roll < 0.62:
            events.append(revoke(t, rng.choice(["k_d1", "k_g1"]), rng.choice([None, t, max(0, t - 5000)])))
        else:
            events.append(review(t, rng.choice(sent)["id"]))
    return events


def test_refused_decisions_are_the_only_difference_from_version_1_1_on_random_traces():
    # SPEC 6 (AUD-14) adds one condition to a decision and nothing else.  Without the field, or with a window that
    # covers everything, the output of spec_oracle_v2.py is reproduced.  With a window, the decisions outside it are
    # the only ones that differ.  They change nothing (the trace in which they name no message gives the same output
    # for every other event); their verdict is REFUSED where version 1.1 finds an open case at that point and
    # NO_CASE where it finds none [A25].
    rng = random.Random(14)
    seen = {"refused": 0, "no_case": 0, "released_inside": 0}
    for round_number in range(300):
        events = random_events(rng)
        plain = trace(events, **RANDOM_PARAMS)
        baseline = run_v2(plain)
        assert run(plain) == baseline, round_number
        assert run(with_reviewer(plain, 0, FOREVER)) == baseline, round_number
        times = sorted({e["t"] for e in events})
        nbf = rng.choice(times)
        exp = rng.choice([x for x in times if x >= nbf])
        outside = {i for i, e in enumerate(events) if e["type"] == "review" and not nbf <= e["t"] <= exp}

        def without(dropped):
            """The trace in which the decisions at these positions name a message that does not exist."""
            return trace([dict(e, message="nobody") if i in dropped else e for i, e in enumerate(events)],
                         **RANDOM_PARAMS)
        want, got = run_v2(without(outside)), run(with_reviewer(plain, nbf, exp))
        for part in ("dispositions", "reasons", "authoritative"):
            assert got[part] == want[part], (round_number, part)
        for position, verdict in got["reviews"].items():
            if int(position) not in outside:
                assert verdict == want["reviews"][position], (round_number, position)
                seen["released_inside"] += verdict == "RELEASED"
            else:
                # what version 1.1 says to this one decision when every other decision outside the window is a no-op
                had_case = run_v2(without(outside - {int(position)}))["reviews"][position] != "NO_CASE"
                assert verdict == ("REFUSED" if had_case else "NO_CASE"), (round_number, position)
                seen["refused" if had_case else "no_case"] += 1
    assert all(seen.values()), "the random traces do not exercise the rule: %s" % seen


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
