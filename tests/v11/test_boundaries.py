"""Boundary traces for the three comparisons the random traces never hit (survivors of the mutation test E11-13M):
each at exact equality, where the specification's inclusive bound applies.  Added after the mutation run; they pin the
boundary behaviour and show the mutants are caught, they are not independent validation."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "experiments" / "v11"))

import differential_oracle as D  # noqa: E402
import mutation_oracle as M      # noqa: E402

PARAMS = {"skew_max_ms": 1_000, "h_max_ms": 20_000, "retry_window_ms": 3_000, "rotation_grace_ms": 2_000,
          "max_seq_jump": 5, "epoch_drain_ms": 30_000, "gap_close_ms": 30_000, "on_revoked_buffered": "quarantine"}


def msg(t, mid, ts, mode="live"):
    return {"t": t, "type": "msg", "id": mid, "did": "d1", "aid": "a1", "ep": 0, "seq": 0, "prev_msg": None,
            "value": 1, "ts": ts, "origin_key": "dk-d1", "gateway": "g1", "relay_key": "wk-g1", "mode": mode,
            "tamper": None}


def trace(events, device_exp=10 ** 9):
    return {"params": PARAMS, "release_evidence": "discretionary", "devices": {"d1": {"asset": "a1", "signing": True}},
            "gateways": {"g1": {"relay": ["d1"]}},
            "keys": {"dk-d1": {"kind": "device", "owner": "d1", "nbf": 0, "exp": device_exp},
                     "wk-g1": {"kind": "workload", "owner": "g1", "nbf": 0, "exp": 10 ** 9}},
            "events": events, "end_t": events[-1]["t"] + 1_000}


def mutant(mid):
    old, new = next((o, n) for i, _, o, n in M.SOURCE_MUTANTS if i == mid)
    return M.build(mid, old, new)


def agree_and_mutant_differs(tr, mid):
    oracle = D.load_oracle()
    assert D.compare(tr, oracle) == {}, "implementation and specification oracle must agree at the boundary"
    assert D.compare(tr, oracle, mutant(mid)) != {}, f"mutant {mid} survives the boundary trace"


def test_grace_bound_is_inclusive():
    # device key expires at 5 s; a buffered statement arrives exactly rotation_grace (2 s) later
    agree_and_mutant_differs(trace([msg(7_000, "m1", ts=4_990, mode="buffered")], device_exp=5_000), "grace-boundary")


def test_taint_bound_is_inclusive():
    # committed exactly at the compromise time given by a later revocation
    tr = trace([msg(3_000, "m1", ts=2_990), {"t": 5_000, "type": "revoke", "key": "dk-d1", "t_comp": 3_000}])
    agree_and_mutant_differs(tr, "taint-boundary")


def test_retry_window_bound_is_inclusive():
    # the same statement again exactly retry_window after its first receipt: a retry, not a suspected replay.  The
    # disposition is DUPLICATE either way, so only the reason code (not compared by the differential test) shows it.
    first = msg(1_000, "m1", ts=990)
    tr = trace([first, dict(first, t=4_000, id="m2")])
    reason = D.TraceRun(tr).run()["reasons"]["m2"]
    mutated = D.TraceRun(tr, mutant("retry-window-boundary")).run()["reasons"]["m2"]
    assert reason == "RETRY" and mutated != reason, (reason, mutated)


def reviewer_trace(window):
    """A stale statement (quarantined STALE_TS) and one review at exactly t = 40 s, by a reviewer with the given window."""
    tr = trace([msg(30_000, "m1", 1_000), {"t": 40_000, "type": "review", "message": "m1"}])
    tr["reviewer"] = window
    return tr


def test_reviewer_validity_start_is_inclusive():
    # the reviewer's credential becomes valid exactly at the review time: the decision is accepted
    agree_and_mutant_differs(reviewer_trace({"nbf": 40_000, "exp": 10 ** 9}), "reviewer-start-boundary")


def test_reviewer_validity_end_is_inclusive():
    # the reviewer's credential ends exactly at the review time: the decision is still accepted
    agree_and_mutant_differs(reviewer_trace({"nbf": -60_000, "exp": 40_000}), "reviewer-end-boundary")
