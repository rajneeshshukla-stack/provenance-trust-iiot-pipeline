"""Build a testbed World for any V11 arm, reusing the unchanged scenario code.

The scenario is built with the frozen base system (PBTI, PBTI-R or B5, which also provisions the reviewer exactly as
registered), then the system under test is replaced before any event runs, and the tracer is attached to it.
"""
from __future__ import annotations

from ..scenarios import build
from ..temporal import Tracer
from .branch_preserving import BranchPreserving
from .feed_variants import FeedVariant
from .hardening import HardenedPBTI
from .pairs import MultiVerifier, PairTracer

ONESHOT = {}                                                     # registered: R = 60 s, C = 10 s, one-shot
EVENT = {"review_mode": "event", "review_delay_ms": 0, "review_rule": "defer"}
REVIEWS = {None: None, "oneshot": ONESHOT, "event": EVENT}


def arm(name, kind, review=None, **params):
    return {"arm": name, "kind": kind, "review": review, "params": params}


ARMS = {a["arm"]: a for a in [
    arm("PBTI", "pbti"),
    arm("PBTI-R-60/10", "pbti", "oneshot"),
    arm("PBTI-R-ev", "pbti", "event"),
    arm("B5-60/10", "feed", "oneshot"),
    arm("B5-ev", "feed", "event"),
    arm("B5s", "feed", recovery=False),
    arm("B5-RA-60/10", "feed", "oneshot", release_mode="readmit"),
    arm("B5-RA-ev", "feed", "event", release_mode="readmit"),
    arm("B5-RT0-60/10", "feed", "oneshot", release_mode="readmit_t0"),
    arm("B5-FC-60/10", "feed", "oneshot", resume_rule="fork_cases"),
    arm("B5-W60-60/10", "feed", "oneshot", resume_rule="window", resume_window_ms=60_000),
    arm("B5-RA-FC-60/10", "feed", "oneshot", release_mode="readmit", resume_rule="fork_cases"),
    arm("B5-RA-W60-60/10", "feed", "oneshot", release_mode="readmit", resume_rule="window", resume_window_ms=60_000),
    arm("BP", "bp"),
    arm("BP-R-60/10", "bp", "oneshot"),
    arm("PBTI-SH", "sh"),
    arm("PBTI-H", "hardened", require_prev=True, max_epoch_advance=1),
    arm("MV-part4", "multi", n=4, routing="partition"),
    arm("MV-rr4", "multi", n=4, routing="shared_rr"),
    arm("MV-rand4", "multi", n=4, routing="shared_random"),
]}


def build_arm(scenario: str, spec: dict, seed: int, temporal: bool = True, policy_params: dict | None = None, **kw):
    """Returns (world, pair_level) where pair_level says which temporal metric path applies."""
    kind, review, params = spec["kind"], spec.get("review"), dict(spec.get("params", {}))
    cfg_kw = dict(kw)
    rcfg = REVIEWS[review]
    if rcfg:
        cfg_kw.update(rcfg)
    if kind == "feed":
        base = "B5" if params.get("recovery", True) else "B5S"
    elif kind == "sh":
        base = "PBTI-SH"
    else:
        base = "PBTI-R" if review else "PBTI"
    w = build(scenario, base, seed, temporal=False, **cfg_kw)
    if policy_params:
        doc = dict(w.policy.current().doc)
        doc["params"] = dict(doc["params"], **policy_params)
        w.policy.versions.clear()
        w.policy.update(doc, 0)
    pair_level = False
    args = (w.trust, w.policy, w.vkeys)
    vcfg = dict(cfg=w.cfg.vcfg)
    if kind == "feed":
        w.sys = FeedVariant(*args, review_mode=w.cfg.review_mode, **vcfg, **params)
    elif kind == "bp":
        w.sys = BranchPreserving(*args, **vcfg)
        pair_level = True
    elif kind == "hardened":
        w.sys = HardenedPBTI(*args, **vcfg, **params)
    elif kind == "multi":
        w.sys = MultiVerifier(*args, seed=seed, **vcfg, **params)
        pair_level = True
    if kind not in ("pbti", "sh"):
        w.sys.release_evidence = w.cfg.release_evidence
    if temporal:
        w.cfg.temporal = True
        w.tracer = PairTracer(w) if pair_level else Tracer(w)
    return w, pair_level
