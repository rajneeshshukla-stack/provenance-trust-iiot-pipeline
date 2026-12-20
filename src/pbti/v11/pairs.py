"""Pair-level authority tracing and a multi-verifier composite.

PairTracer tracks every (identity, content key) pair separately, for systems in which one identity can have several
authoritative contents at once (branch-preserving comparator; several verifiers).  Its log keys are (identity,
content), so metrics.legit_population(pair_keys=True) must be used with it.

MultiVerifier runs K independent PBTI verifiers that share the identity authority and policy store but not their
event registries (E11-10; Reviewer 2 point 17).  routing="partition" sends every message of a device to one
instance; "shared_rr" (round robin) and "shared_random" model an MQTT shared subscription, which does not keep a
device on one consumer.  A pair is authoritative for consumers if any instance holds it authoritative.
"""
from __future__ import annotations

import random

from ..crypto import sha256
from ..envelope import content_key, pbti_parse
from ..temporal import Tracer, _eid_and_pred
from ..verifier import PBTIVerifier


def auth_contents(v, key) -> set:
    if hasattr(v, "auth_contents"):
        return v.auth_contents(key)
    s = v.reg.slots.get(key)
    if s is None or s.obs_first is None or not v.is_authoritative(key, s):
        return set()
    o = s.obs_first
    return {content_key(o["did"], o["aid"], o["ts"], o["sch"], o["pl"])}


class PairTracer(Tracer):
    def __init__(self, world):
        self.w = world
        self.sys = sys_ = world.sys
        self.status: dict = {}
        self.log: list = []
        self.receipts: dict = {}
        self.instances = list(getattr(sys_, "v", [sys_]))
        self._evs = [0] * len(self.instances)
        for name in ("ingest", "apply_review", "finalize"):
            if hasattr(sys_, name):
                setattr(sys_, name, self._wrap_pairs(name, getattr(sys_, name)))
        for v in self.instances:                       # taint and gap closure happen inside ticks
            setattr(v, "_tick", self._wrap_tick(v._tick))

    def _wrap_tick(self, fn):
        def wrapped(t):
            r = fn(t)
            self.flush(int(t), set())
            return r
        return wrapped

    def _wrap_pairs(self, name, fn):
        def wrapped(*a, **kw):
            r = fn(*a, **kw)
            t = a[1] if name in ("ingest", "apply_review") else a[0]
            cand = set()
            if name == "ingest":
                cand |= _eid_and_pred(a[0])
            elif name == "apply_review":
                case = self.sys.qcases.get(a[0].get("case"))
                if case and case.get("eid"):
                    did, ep, sq = case["eid"]
                    cand |= {(did, ep, sq), (did, ep, sq - 1)}
            self.flush(int(t), cand)
            return r
        return wrapped

    def note_receipt(self, t, wire, label):
        return None

    def flush(self, t: int, cand: set) -> None:
        for i, v in enumerate(self.instances):
            ev = v.reg.state_events
            if len(ev) != self._evs[i]:
                cand |= {e[1] for e in ev[self._evs[i]:]}
                self._evs[i] = len(ev)
        for key in cand:
            new = set()
            for v in self.instances:
                new |= auth_contents(v, key)
            old = self.status.get(key, set())
            if new == old:
                continue
            for ck in old - new:
                self.log.append((t, (key, ck), ck, None, None, None))
            for ck in new - old:
                self.log.append((t, (key, ck), None, ck, None, None))
            if new:
                self.status[key] = new
            else:
                self.status.pop(key, None)

    def end_state(self) -> set:
        return {((k, ck), ck) for k, cks in self.status.items() for ck in cks}


class _NoProc:
    cur: dict = {}
    versions: dict = {}


class MultiVerifier:
    name = "MULTI"

    def __init__(self, trust, policy, vkeys, cfg=None, n: int = 4, routing: str = "partition", seed: int = 0):
        if routing not in ("partition", "shared_rr", "shared_random"):
            raise ValueError(routing)
        self.v = [PBTIVerifier(trust, policy, vkeys, cfg=cfg) for _ in range(n)]
        self.n, self.routing = n, routing
        self._rr = 0
        self._rng = random.Random(seed * 101 + 17)
        self.proc = _NoProc()
        self.qcases: dict = {}
        self.per_instance = [0] * n

    def _route(self, wire: bytes) -> int:
        if self.routing == "partition":
            try:
                did = pbti_parse(wire)[0]["did"]
            except Exception:  # noqa: BLE001
                return 0
            return sha256(did.encode())[0] % self.n
        if self.routing == "shared_rr":
            self._rr += 1
            return (self._rr - 1) % self.n
        return self._rng.randrange(self.n)

    def ingest(self, wire: bytes, t: int, meta=None):
        i = self._route(wire)
        self.per_instance[i] += 1
        return self.v[i].ingest(wire, t, meta)

    def advance(self, t: int) -> None:
        for v in self.v:
            v.advance(t)

    def finalize(self, t: int) -> None:
        for v in self.v:
            v.finalize(t)

    def authoritative(self):
        for v in self.v:
            yield from v.authoritative()

    def disposition_counts(self) -> dict:
        out: dict = {}
        for v in self.v:
            for k, c in v.counts.items():
                out[k] = out.get(k, 0) + c
        return out
