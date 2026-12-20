"""Simplified branch-preserving comparator (E11-14; Reviewer 2 point 21).

Same admission as PBTI (signatures, lifecycle, policy, freshness, epoch and sequence checks), but a conflict does not
withdraw anything: every admitted version of an identity is authoritative as a separate branch, and the identity is
flagged as conflicted for consumers.  This follows the accept-as-branches response of the Global Data Plane and of
Byzantine-tolerant CRDTs, reduced to what an ingestion pipeline exposes to consumers; it is not a re-implementation of
either system.  Retroactive taint by compromise time applies to all branches of a tainted identity.
"""
from __future__ import annotations

from ..crypto import b64u, sha256
from ..envelope import content_key
from ..registry import COMMITTED, EpochState
from ..verifier import ACCEPT, DUPLICATE, PBTIVerifier


class BranchPreserving(PBTIVerifier):
    name = "BP"

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.branch_obs: dict = {}            # identity -> {content digest: observation}
        self.conflicted: set = set()

    def _history(self, ev, wire, obs, rel, cb_obs, wid, kid, wkid, t, params, ann, waive=frozenset()):
        did, ep, seq = obs["did"], obs["ep"], obs["seq"]
        cd = b64u(sha256(cb_obs))
        ev["cd"] = cd
        key = (did, ep, seq)
        reg = self.reg
        slot = reg.slots.get(key)
        if slot is not None and cd in slot.versions:
            if slot.wid_first == wid and t - slot.t_first <= params["retry_window_ms"]:
                return self._finish(ev, wire, DUPLICATE, "RETRY", ann=ann)
            return self._finish(ev, wire, DUPLICATE, "SUSPECTED_REPLAY", ann=ann)
        stream = reg.stream(did)
        es = stream.epochs.get(ep)
        if es is not None and es.in_closed(seq) and (slot is None or not slot.versions) and "STALE_SLOT" not in waive:
            return self._q(ev, wire, "STALE_SLOT")
        if (ep < stream.max_ep and t - stream.epochs[stream.max_ep].t_open > params["epoch_drain_ms"]
                and "STALE_EPOCH" not in waive):
            return self._q(ev, wire, "STALE_EPOCH")
        hw = es.hw if es is not None else -1
        if seq > hw + params["max_seq_jump"]:
            return self._q(ev, wire, "SEQ_JUMP")
        slot = reg.slot(key, create=True)
        before = slot.state()
        slot.versions[cd] = ev["w"]
        if len(slot.versions) == 1:
            slot.t_first, slot.wid_first, slot.kid, slot.wkid = t, wid, kid, wkid
            slot.ts, slot.aid, slot.obs_first = obs["ts"], obs["aid"], obs
            reg.by_kid.setdefault(kid, []).append(key)
        if seq > 0 and obs["prev"] is not None:
            ps = reg.slot((did, ep, seq - 1), create=True)
            if ps.implied is None:
                ps.implied = set()
            ps.implied.add(obs["prev"])
            if ps.versions and len(ps.digests()) > 1:
                self.conflicted.add((did, ep, seq - 1))
        if before == "ABSENT":
            if es is None:
                es = stream.epochs[ep] = EpochState(t)
            if ep > stream.max_ep:
                stream.max_ep = ep
            es.note_seq(seq, t)
        if len(slot.digests()) > 1:
            self.conflicted.add(key)
        self.branch_obs.setdefault(key, {})[cd] = obs
        rec = self._finish(ev, wire, ACCEPT, "COMMITTED_BRANCH" if key in self.conflicted else "COMMITTED",
                           ann=ann, ns="raw")
        self.proc.add((key, cd), obs["aid"], obs["ts"], obs["pl"], ev["w"],
                      content_key(did, obs["aid"], obs["ts"], obs["sch"], obs["pl"]), (ep, seq))
        return rec

    def _apply_taints(self, t: int) -> None:
        for (_seen, rev) in self.trust.drain_new():
            if rev.t_comp_ms is None:
                continue
            for key in self.reg.by_kid.get(rev.kid, []):
                s = self.reg.slots[key]
                if s.versions and not s.tainted and s.t_first >= rev.t_comp_ms:
                    s.tainted = True
                    self.taint_events += 1
                    self.reg.record_change(t, key, COMMITTED, "COMMITTED+TAINTED", "REVOCATION:" + rev.kid)
                    for cd in self.branch_obs.get(key, {}):
                        self.proc.remove((key, cd), "TAINT_CORRECTION")

    def is_authoritative(self, key, s) -> bool:
        return bool(s.versions) and not s.tainted

    def auth_contents(self, key) -> set:
        s = self.reg.slots.get(key)
        if s is None or not self.is_authoritative(key, s):
            return set()
        return {content_key(o["did"], o["aid"], o["ts"], o["sch"], o["pl"])
                for o in self.branch_obs.get(key, {}).values()}

    def authoritative(self):
        for key, branches in self.branch_obs.items():
            if self.reg.slots[key].tainted:
                continue
            for o in branches.values():
                yield key, content_key(o["did"], o["aid"], o["ts"], o["sch"], o["pl"])
