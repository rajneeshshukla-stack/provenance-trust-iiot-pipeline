"""Crash recovery after a reviewed release (audit finding AUD-13): the recovered log equals the live log, the release-evidence
policy is honoured or recovery stops, and a log written by another implementation version is not recovered as
authoritative.  The scenarios are those of experiments/v11/recovery_probe.py."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "experiments" / "v11"))

import recovery_probe as P      # noqa: E402
from pbti.v11 import durable    # noqa: E402


def recover(path, ids, end, **kw):
    rv, _ = durable.recover(str(path), *ids, **kw)
    rv.finalize(end)
    return rv


def test_log_without_review_recovers_exactly(tmp_path):
    trust, policy, vkeys, sk, rk = P.identity()
    store = durable.DurableStore(str(tmp_path / "plain.db"), fresh=True)
    v = durable.attach_durability(P.CAND.PBTIVerifier(trust, policy, vkeys, store=store), store)
    v.ingest(P.wire(sk, "dk-ok"), 10_000, {"tid": P.WID})
    v.finalize(20_000)
    assert P.summary(recover(tmp_path / "plain.db", (trust, policy, vkeys), 20_000)) == P.summary(v)


def test_reviewed_release_recovers_the_live_log(tmp_path):
    ids, v, receipt, outcome, end = P.reviewed_release(P.CAND, tmp_path / "a.db", "dk-ok", revoked=True)
    assert outcome == "RELEASED"
    rv = recover(tmp_path / "a.db", ids, end)
    assert P.summary(rv) == P.summary(v)                # same records, same authority, same Merkle root


def test_refused_release_stays_refused_with_the_deployment_policy(tmp_path):
    ids, v, receipt, outcome, end = P.reviewed_release(P.CAND, tmp_path / "c.db", "dk-ok", revoked=True,
                                                       release_evidence="none", review_t=20_000, end=30_000, value=666)
    assert outcome.startswith("RELEASE_FAILED") and P.summary(v)["authoritative"] == 0
    rv = recover(tmp_path / "c.db", ids, end, release_evidence="none")
    assert P.summary(rv) == P.summary(v)


def test_recovery_with_the_wrong_policy_stops(tmp_path):
    ids, v, receipt, outcome, end = P.reviewed_release(P.CAND, tmp_path / "c.db", "dk-ok", revoked=True,
                                                       release_evidence="none", review_t=20_000, end=30_000, value=666)
    with pytest.raises(RuntimeError, match="replay diverged"):
        recover(tmp_path / "c.db", ids, end)            # the default policy would have released it


def test_log_of_the_evaluated_implementation_is_not_recovered_as_authoritative(tmp_path):
    # statement received only before its key's validity start, released by the evaluated implementation
    ids, v, receipt, outcome, end = P.reviewed_release(P.evaluated_module(), tmp_path / "b.db", "dk-early", revoked=True)
    assert outcome == "RELEASED" and P.summary(v)["authoritative"] == 1
    with pytest.raises(RuntimeError, match="replay diverged"):
        recover(tmp_path / "b.db", ids, end)
