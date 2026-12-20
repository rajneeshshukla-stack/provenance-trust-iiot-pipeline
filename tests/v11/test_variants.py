import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "experiments" / "v11"))

import workloads  # noqa: E402,F401
from pbti.b5_corrected import B5Corrected  # noqa: E402
from pbti.oracle import evaluate  # noqa: E402
from pbti.scenarios import build  # noqa: E402
from pbti.temporal import Tracer, temporal_metrics  # noqa: E402
from pbti.v11.arms import ARMS, EVENT, build_arm  # noqa: E402
from pbti.v11.metrics import horizon_metrics, legit_population  # noqa: E402

TIMING = ("_us", "wall_s")
SHORT = dict(duration_ms=200_000, drain_ms=60_000)


def outcomes(w):
    r = evaluate(w)
    r.update(temporal_metrics(w))
    return {k: v for k, v in r.items() if not any(t in k for t in TIMING)}


def reference_b5(scenario, seed, review):
    w = build(scenario, "B5", seed, temporal=False, **(EVENT if review == "event" else {}), **SHORT)
    w.sys = B5Corrected(w.trust, w.policy, w.vkeys, cfg=w.cfg.vcfg, review_mode=w.cfg.review_mode)
    w.cfg.temporal = True
    w.tracer = Tracer(w)
    w.run()
    return outcomes(w)


@pytest.mark.parametrize("scenario", ["S05_stolen_key", "S99_mixed"])
@pytest.mark.parametrize("review", ["oneshot", "event"])
def test_default_feed_variant_is_b5_corrected(scenario, review):
    ref = reference_b5(scenario, 1, review)
    w, _ = build_arm(scenario, ARMS["B5-ev" if review == "event" else "B5-60/10"], 1, **SHORT)
    w.run()
    got = outcomes(w)
    diff = {k: (ref.get(k), got.get(k)) for k in set(ref) | set(got) if ref.get(k) != got.get(k)}
    assert not diff, diff


@pytest.mark.parametrize("scenario,arm", [("S05_stolen_key", "B5-60/10"), ("S99_mixed", "PBTI-R-ev"),
                                          ("S99_mixed", "B5-RA-FC-60/10")])
def test_horizon_metrics_match_registered_at_run_end(scenario, arm):
    w, _ = build_arm(scenario, ARMS[arm], 2, **SHORT)
    w.run()
    r = evaluate(w)
    t = temporal_metrics(w)
    h = horizon_metrics(w.tracer.log, legit_population(w), w.cfg.duration_ms + w.cfg.drain_ms)
    assert h["n"] == t["tm_reach"]
    assert h["W"] * h["n"] == pytest.approx(t["tm_wh_rec_s"], abs=1e-6)
    assert h["NLX"] == pytest.approx(t["tm_nl_rec_s"], abs=1e-9)
    assert h["AV5"] == pytest.approx(t["tm_avail_5s"], abs=1e-12)
    assert h["O1"] == r["nonlegit_auth"]
    assert h["O2"] == r["legit_missing"]
    assert h["W"] == pytest.approx(h["W_delay"] + h["W_interrupted"] + h["W_lost_after"] + h["W_never"])
    assert t["tm_end_state_matches_authoritative"]


def test_readmission_check_matches_fresh_verifier():
    from pbti.v11.feed_variants import admission_failure
    from pbti.verifier import PBTIVerifier

    w = build("S99_mixed", "PBTI", 3, **SHORT)
    captured = []
    w.hooks_deliver.append(lambda world, gw, e, wire, meta, label: captured.append((wire, meta)) or None)
    w.run()
    probe_t = [w.cfg.duration_ms + w.cfg.drain_ms, 130_000, 201_000]
    checked = Counter()
    for t in probe_t:
        v = PBTIVerifier(w.trust, w.policy, w.vkeys, cfg=w.cfg.vcfg)
        ref = PBTIVerifier(w.trust, w.policy, w.vkeys, cfg=w.cfg.vcfg)
        for wire, meta in captured[::11]:
            got = admission_failure(v, wire, t, t) if _parses(wire) else "skip"
            if got == "skip":
                continue
            fresh = PBTIVerifier(w.trust, w.policy, w.vkeys, cfg=w.cfg.vcfg)
            r = fresh.ingest(wire, t, meta)
            if r.disp in ("ACCEPT",):
                assert got is None, (got, r)
            elif r.disp in ("REJECT", "QUARANTINE") and r.why.split(":")[0] not in ("SEQ_JUMP",):
                assert got == r.why or (got or "").split(":")[0] == r.why.split(":")[0], (got, r)
            checked[r.disp] += 1
        del ref
    assert checked["ACCEPT"] > 100 and checked["REJECT"] + checked["QUARANTINE"] > 20, checked


def _parses(wire):
    from pbti.envelope import pbti_parse
    try:
        pbti_parse(wire)
        return True
    except Exception:  # noqa: BLE001
        return False


def test_partitioned_multi_verifier_matches_single():
    w1, _ = build_arm("S99_mixed", ARMS["PBTI"], 4, **SHORT)
    w1.run()
    a = Counter(ck for _, ck in w1.sys.authoritative())
    w2, pair = build_arm("S99_mixed", ARMS["MV-part4"], 4, **SHORT)
    w2.run()
    b = Counter(ck for _, ck in w2.sys.authoritative())
    assert pair and a == b
    h1 = horizon_metrics(w1.tracer.log, legit_population(w1), 260_000)
    h2 = horizon_metrics(w2.tracer.log, legit_population(w2, pair_keys=True), 260_000)
    for k in ("W", "NLX", "O1", "O2", "AV5"):
        assert h1[k] == pytest.approx(h2[k]), k


def test_branch_preserving_keeps_both_versions():
    w, pair = build_arm("S05_stolen_key", ARMS["BP"], 1, **SHORT)
    w.run()
    contested = [k for k, s in w.sys.reg.slots.items() if len(s.versions) > 1]
    assert pair and contested
    for k in contested:
        if not w.sys.reg.slots[k].tainted:
            assert len(w.sys.auth_contents(k)) == len(w.sys.branch_obs[k]) >= 2
    w0, _ = build_arm("S05_stolen_key", ARMS["PBTI"], 1, **SHORT)
    w0.run()
    bp = Counter(ck for _, ck in w.sys.authoritative())
    base = Counter(ck for _, ck in w0.sys.authoritative())
    assert not base - bp                      # everything PBTI keeps, the branch-preserving response keeps too
    assert w.tracer.end_state() == {((k, ck), ck) for k, ck in w.sys.authoritative()}


def test_hardening_leaves_benign_run_unchanged():
    w1, _ = build_arm("S11_disconnect_recover", ARMS["PBTI"], 1, **SHORT)
    w1.run()
    w2, _ = build_arm("S11_disconnect_recover", ARMS["PBTI-H"], 1, **SHORT)
    w2.run()
    o1, o2 = outcomes(w1), outcomes(w2)
    assert (o1["legit_missing"], o1["nonlegit_auth"]) == (o2["legit_missing"], o2["nonlegit_auth"])


@pytest.mark.parametrize("scenario", ["V11_W_hetero", "V11_W_bursty", "V11_W_outage", "V11_W_multifork",
                                      "V11_REV_exploit", "V11_IMP"])
def test_new_scenarios_run(scenario):
    kw = dict(SHORT, duration_ms=300_000) if scenario.startswith("V11_REV") else SHORT
    w, _ = build_arm(scenario, ARMS["B5-60/10"], 3000, **kw)
    workloads.instrument(scenario, w)
    w.run()
    r = outcomes(w)
    assert r["n_reachable"] > 1000
    assert r["tm_end_state_matches_authoritative"]
