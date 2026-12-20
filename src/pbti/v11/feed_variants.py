"""Feed-level variants of the corrected comparator (pbti/b5_corrected.py) that vary one design choice at a time.

release_mode  -- what releasing a held (already admitted) observation does:
    "direct"      B5 as specified: commit without re-running admission.
    "readmit"     re-run the state-dependent admission checks at release time, waiving only the feed hold
                  (the semantics PBTI applies to its own reviewed releases).
    "readmit_t0"  as "readmit" for revocation and policy (evaluated at release time), but key-validity windows and
                  freshness are evaluated at the original receipt time, when they were satisfied.
resume_rule   -- when a forked feed stops holding new arrivals:
    "all_decided" B5 as specified: no hold case of the feed is undecided.
    "fork_cases"  the cases raised by the fork itself are decided (those opened at detection; if none, the first
                  hold case opened afterwards).  Observations held meanwhile stay held until their own review.
    "window"      as "all_decided", but the hold on new arrivals also ends resume_window_ms after detection.
With release_mode="direct" and resume_rule="all_decided" the class behaves exactly like B5Corrected
(tests/v11/test_variants.py).
"""
from __future__ import annotations

from collections import Counter

from ..b5_corrected import B5Corrected
from ..canonical import canonical_bytes
from ..crypto import DOMAIN_OBS, DOMAIN_REL, b64u, sha256, verify
from ..envelope import pbti_parse
from ..registry import COMMITTED
from ..review import REJECTED, RELEASED

RELEASE_MODES = ("direct", "readmit", "readmit_t0")
RESUME_RULES = ("all_decided", "fork_cases", "window")


def admission_failure(v, blob: bytes, t_auth: int, t_time: int):
    """State-dependent checks of PBTIVerifier.ingest for an already parsed and admitted statement: signature bindings,
    credential revocation and validity window, path-bound policy, freshness.  Revocation and policy are evaluated at
    t_auth; validity windows and freshness at t_time.  Returns None if admissible, else the reason ingest gives.
    With t_auth == t_time this matches a fresh verifier's decision (tested)."""
    obs, osig, rel, rsig = pbti_parse(blob)
    cb_obs, cb_rel = canonical_bytes(obs), canonical_bytes(rel)
    kd, kw = v.trust.key(obs["kid"]), v.trust.key(rel["wkid"])
    if kd is None or kw is None:
        return "UNKNOWN_KEY"
    wid = rel["wid"]
    if kw.kind != "workload" or kw.subject != wid:
        return "KEY_SUBJECT_MISMATCH"
    if kd.kind == "device":
        if kd.subject != obs["did"]:
            return "KEY_SUBJECT_MISMATCH"
        origin = "device"
    elif kd.kind == "workload":
        if kd.subject != wid:
            return "KEY_SUBJECT_MISMATCH"
        origin = "workload"
    else:
        return "KEY_KIND_INVALID"
    if not verify(kw.pk, DOMAIN_REL, cb_rel, rsig):
        return "INTEGRITY_RELAY"
    if rel["odig"] != b64u(sha256(cb_obs + osig)):
        return "BINDING_MISMATCH"
    if not verify(kd.pk, DOMAIN_OBS, cb_obs, osig):
        return "INTEGRITY_OBS"
    params = v.pdp.params(t_auth)
    for info in (kd, kw):
        if v.trust.status(info.kid, t_auth) is not None:
            if rel["mode"] == "buffered" and params["on_revoked_buffered"] == "quarantine":
                return "REVOKED_BUFFERED:" + info.kind
            return "REVOKED:" + info.kind
    for info in (kd, kw):
        if t_time < info.nbf_ms:
            return "KEY_NOT_YET_VALID:" + info.kind
        if t_time > info.exp_ms and t_time - info.exp_ms > params["rotation_grace_ms"]:
            return "KEY_EXPIRED:" + info.kind
    permit, why, _ = v.pdp.evaluate(obs["did"], obs["aid"], wid, obs["sch"], origin, t_auth)
    if not permit:
        return "UNAUTHORIZED:" + why
    if obs["ts"] > t_time + params["skew_max_ms"]:
        return "FUTURE_TS"
    if t_time - obs["ts"] > params["h_max_ms"]:
        return "STALE_TS"
    return None


class FeedVariant(B5Corrected):
    def __init__(self, *args, recovery: bool = True, review_mode: str = "periodic", release_mode: str = "direct",
                 resume_rule: str = "all_decided", resume_window_ms: int = 60_000, **kw):
        if release_mode not in RELEASE_MODES or resume_rule not in RESUME_RULES:
            raise ValueError((release_mode, resume_rule))
        super().__init__(*args, recovery=recovery, review_mode=review_mode, **kw)
        self.release_mode, self.resume_rule, self.resume_window_ms = release_mode, resume_rule, resume_window_ms
        # the auditor's decision replay re-creates the class from these arguments
        self.init_kw.update(release_mode=release_mode, resume_rule=resume_rule, resume_window_ms=resume_window_ms)
        self.readmit_refused: Counter = Counter()
        self.window_resumes = 0

    # ------------------------------------------------------------------ release operation
    def _release(self, wd: str, case: dict, t: int) -> str:
        if case["reason"] == "FEED_FORK_HOLD" and self.release_mode != "direct":
            s = self.reg.slots.get(tuple(case["eid"]))
            if s is not None and s.state() == COMMITTED and not s.tainted:
                blob = self.store.get_blob("q", wd) or self.store.get_blob("raw", wd)
                why = admission_failure(self, blob, t, t if self.release_mode == "readmit" else s.t_first)
                if why is not None:
                    case["state"] = REJECTED      # stays held: not authoritative
                    self.readmit_refused[why.split(":")[0]] += 1
                    return "RELEASE_FAILED:" + why
        return super()._release(wd, case, t)

    # ------------------------------------------------------------------ resume rule
    def advance(self, t: int) -> None:
        if self.resume_rule == "window" and self.fork:
            for feed in [f for f, fk in self.fork.items() if t >= fk["t"] + self.resume_window_ms]:
                del self.fork[feed]
                self.resumed_feeds += 1
                self.window_resumes += 1
        super().advance(t)

    def _ensure_hold_case(self, key: tuple, wd: str, t: int, tid) -> None:
        super()._ensure_hold_case(key, wd, t, tid)
        if self.resume_rule == "fork_cases":
            fk = self.fork.get((key[0], key[1]))
            if fk is not None and (t == fk["t"] or not fk.get("orig")):
                fk.setdefault("orig", set()).add(wd)

    def _maybe_resume(self, feed: tuple, t: int) -> None:
        if self.resume_rule != "fork_cases":
            return super()._maybe_resume(feed, t)
        fk = self.fork.get(feed)
        if fk is None or not fk.get("orig"):
            return None
        if all(self.qcases[wd]["state"] in (RELEASED, REJECTED) for wd in fk["orig"]):
            del self.fork[feed]
            self.resumed_feeds += 1
        return None

    def v9_counters(self) -> dict:
        out = super().v9_counters()
        out.update(release_mode=self.release_mode, resume_rule=self.resume_rule,
                   readmit_refused=dict(self.readmit_refused), readmit_refused_n=sum(self.readmit_refused.values()),
                   window_resumes=self.window_resumes, resumed_feeds_n=self.resumed_feeds)
        return out
