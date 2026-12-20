"""Focused tests of what specification 1.1 changes, run against spec_oracle_v2.py.

Expected values come from PROTOCOL_SPECIFICATION.md 1.1 (SPEC), STATE_MACHINE.md (SM) and TRACE_FORMAT.md, not
from running the oracle.  "[An]" marks an expectation that depends on the reading chosen in item An of
AMBIGUITIES.md.  The trace builders and the version 1 scenarios are those of test_oracle.py.

Run with:  python test_oracle_v2.py     (python -I works too)
"""
import itertools
import os
import random
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))    # -I does not add the script's directory

import test_oracle as v1                                                                        # noqa: E402
from spec_oracle_v2 import run                                                                  # noqa: E402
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
