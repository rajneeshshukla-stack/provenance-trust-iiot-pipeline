"""Optional identity and epoch hardening controls (E11-09; Reviewer 2 point 10).

require_prev        a statement with seq > 0 must name its predecessor, else it is quarantined (MISSING_PREV).
max_epoch_advance   a new epoch may exceed the highest seen epoch of the stream by at most this much, else EPOCH_JUMP.
Sequence-jump bounding uses the existing policy parameter max_seq_jump (PBTI default 100,000).
Neither reason is releasable by the reviewer (not in review.RELEASABLE).  Exact duplicates of admitted statements
follow the unchanged duplicate rule.  Limits (see the control traces): an epoch advance within the bound, and a
forgery that names a correct predecessor, are not stopped by these controls.
"""
from __future__ import annotations

from ..crypto import b64u, sha256
from ..verifier import PBTIVerifier


class HardenedPBTI(PBTIVerifier):
    name = "PBTI-H"

    def __init__(self, *args, require_prev: bool = True, max_epoch_advance: int | None = 1, **kw):
        super().__init__(*args, **kw)
        self.require_prev, self.max_epoch_advance = require_prev, max_epoch_advance
        self.init_kw = {"require_prev": require_prev, "max_epoch_advance": max_epoch_advance}

    def _history(self, ev, wire, obs, rel, cb_obs, wid, kid, wkid, t, params, ann, waive=frozenset()):
        did, ep, seq = obs["did"], obs["ep"], obs["seq"]
        cd = b64u(sha256(cb_obs))
        slot = self.reg.slots.get((did, ep, seq))
        if slot is None or cd not in slot.versions:
            st = self.reg.streams.get(did)
            if self.require_prev and seq > 0 and obs["prev"] is None:
                ev["cd"] = cd
                return self._q(ev, wire, "MISSING_PREV")
            if (self.max_epoch_advance is not None and st is not None and st.epochs
                    and ep > st.max_ep + self.max_epoch_advance):
                ev["cd"] = cd
                return self._q(ev, wire, "EPOCH_JUMP")
        return super()._history(ev, wire, obs, rel, cb_obs, wid, kid, wkid, t, params, ann, waive)
