"""AUD-14: a review decision is accepted only while the reviewer's credential is valid at the decision time
(nbf <= t <= exp, no grace); a refused decision leaves the case open.  Specification section 6, "Reviewer credential"."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "experiments" / "v11"))

import recovery_probe as P                      # noqa: E402  (scenario helpers: identities, wires, review)
from pbti.b5 import B5FeedLevel                 # noqa: E402
from pbti.b5_corrected import B5Corrected       # noqa: E402
from pbti.crypto import sha256_hex              # noqa: E402
from pbti.v11.trace_harness import TraceRun     # noqa: E402

RECEIPT_T = 600_000          # a statement stamped at 1 s, received at 600 s: STALE_TS, a releasable reason


def scenario(x509, nbf, exp, t_review, cls=None):
    trust, policy, vkeys, sk, rk = P.identity(x509, nbf, exp)
    v = (cls or P.CAND.PBTIVerifier)(trust, policy, vkeys)
    w = P.wire(sk, "dk-ok", ts=1_000)
    assert v.ingest(w, RECEIPT_T, {"tid": P.WID}).why.startswith("STALE_TS")
    v.advance(t_review)
    return v, w, rk, trust, P.review(v, rk, w, t_review)


def authoritative(v):
    return sum(1 for _ in v.authoritative())


@pytest.mark.parametrize("x509", [True, False])
def test_valid_credential_releases(x509):
    v, w, rk, trust, out = scenario(x509, -60_000, 10 ** 9, 700_000)
    assert out == "RELEASED" and authoritative(v) == 1


@pytest.mark.parametrize("x509", [True, False])
@pytest.mark.parametrize("nbf,exp", [(900_000, 10 ** 9), (-60_000, 5_000)], ids=["not-yet-valid", "expired"])
def test_credential_outside_its_window_is_refused_and_the_case_stays_open(x509, nbf, exp):
    v, w, rk, trust, out = scenario(x509, nbf, exp, 700_000)
    assert out == "INVALID_REVIEWER_CREDENTIAL" and authoritative(v) == 0
    assert v.qcases[sha256_hex(w)]["state"] == "QUARANTINED"            # not closed, not pending


@pytest.mark.parametrize("x509", [True, False])
def test_window_bounds_are_inclusive_and_there_is_no_grace(x509):
    nbf, exp = 700_000, 800_000                                          # whole seconds: exact for X.509 too
    for t, want in ((nbf - 1, "INVALID_REVIEWER_CREDENTIAL"), (nbf, "RELEASED"), (exp, "RELEASED"),
                    (exp + 1, "INVALID_REVIEWER_CREDENTIAL")):
        v, w, rk, trust, out = scenario(x509, nbf, exp, t)
        assert out == want, (x509, t, out)


def test_a_refused_decision_can_be_followed_by_a_valid_one():
    trust, policy, vkeys, sk, rk = P.identity(False, 710_000, 10 ** 9)
    v = P.CAND.PBTIVerifier(trust, policy, vkeys)
    w = P.wire(sk, "dk-ok", ts=1_000)
    v.ingest(w, RECEIPT_T, {"tid": P.WID})
    assert P.review(v, rk, w, 700_000) == "INVALID_REVIEWER_CREDENTIAL" and authoritative(v) == 0
    assert P.review(v, rk, w, 720_000) == "RELEASED" and authoritative(v) == 1


def test_revoked_reviewer_outcome_is_unchanged():
    trust, policy, vkeys, sk, rk = P.identity(False)
    v = P.CAND.PBTIVerifier(trust, policy, vkeys)
    w = P.wire(sk, "dk-ok", ts=1_000)
    v.ingest(w, RECEIPT_T, {"tid": P.WID})
    trust.revoke(rk[1], 650_000, None, "test")
    assert P.review(v, rk, w, 700_000) == "REVIEWER_REVOKED"


@pytest.mark.parametrize("cls", [B5FeedLevel, B5Corrected])
def test_comparator_variants_inherit_the_check(cls):
    v, w, rk, trust, out = scenario(False, -60_000, 5_000, 700_000, cls=cls)
    assert out == "INVALID_REVIEWER_CREDENTIAL" and authoritative(v) == 0


def trace(reviewer):
    t = {"params": dict(P.PARAMS, h_max_ms=20_000, epoch_drain_ms=30_000, gap_close_ms=30_000),
         "release_evidence": "discretionary", "devices": {"d1": {"asset": "a1", "signing": True}},
         "gateways": {"g1": {"relay": ["d1"]}},
         "keys": {"dk-d1": {"kind": "device", "owner": "d1", "nbf": 0, "exp": 10 ** 9},
                  "wk-g1": {"kind": "workload", "owner": "g1", "nbf": 0, "exp": 10 ** 9}},
         "events": [{"t": 30_000, "type": "msg", "id": "m1", "did": "d1", "aid": "a1", "ep": 0, "seq": 0, "prev_msg": None,
                     "value": 1, "ts": 1_000, "origin_key": "dk-d1", "gateway": "g1", "relay_key": "wk-g1", "mode": "buffered",
                     "tamper": None},
                    {"t": 31_000, "type": "review", "message": "m1"},
                    {"t": 45_000, "type": "review", "message": "m1"}],
         "end_t": 50_000}
    if reviewer:
        t["reviewer"] = reviewer
    return t


def test_trace_harness_carries_the_reviewer_window():
    base = TraceRun(trace(None)).run()
    assert base["reasons"]["m1"].startswith("STALE_TS") and base["reviews"] == {"1": "RELEASED", "2": "NO_CASE"}
    late = TraceRun(trace({"nbf": 40_000, "exp": 10 ** 9})).run()
    assert late["reviews"] == {"1": "REFUSED:INVALID_REVIEWER_CREDENTIAL", "2": "RELEASED"} and late["authoritative"]
