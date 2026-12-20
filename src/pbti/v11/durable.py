"""Durable persistence for PBTI (audit finding AUD-01; Reviewer 2 points 18-20).

The historical wall-clock harnesses persisted only raw/quarantine blobs; the evidence log, checkpoints, registry and
current values existed only in memory.  Here every artefact a message produces is queued in the same store and
committed in one SQLite transaction (group commit at message boundaries), so a message is either durably complete or
absent.  An acknowledgement must be sent only after the commit that contains the message.

Recovery replays the durable evidence log (one record per receipt, plus review records) through a fresh verifier,
which rebuilds registry, derived state and checkpoints deterministically.  Trust registry and policy history are
assumed durable in their own services.
"""
from __future__ import annotations

import json
import os
import sqlite3

from ..evidence import EvidenceLog
from ..store import MemoryStore, SQLiteStore
from ..verifier import PBTIVerifier


class DurableStore(SQLiteStore):
    def __init__(self, path: str, synchronous: str = "NORMAL", fresh: bool = True):
        MemoryStore.__init__(self)                       # SQLiteStore.__init__ would delete an existing database
        if fresh:
            for p in (path, path + "-wal", path + "-shm"):
                if os.path.exists(p):
                    os.remove(p)
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute(f"PRAGMA synchronous={synchronous}")
        self.db.execute("CREATE TABLE IF NOT EXISTS blobs(ns TEXT, d TEXT, data BLOB, PRIMARY KEY(ns,d))")
        self.db.execute("CREATE TABLE IF NOT EXISTS alog(tbl TEXT, seq INTEGER, data BLOB, PRIMARY KEY(tbl,seq))")
        self.db.execute("CREATE TABLE IF NOT EXISTS kv(tbl TEXT, k TEXT, data BLOB, PRIMARY KEY(tbl,k))")
        self._pb, self._pa, self._pk = [], [], []
        self.path = path
        self.fault = None                                # test hook: called with the transaction stage
        self.commits = 0

    def flush(self):
        if not (self._pb or self._pa or self._pk):
            return
        cur = self.db.cursor()
        cur.execute("BEGIN")
        if self._pb:
            cur.executemany("INSERT OR IGNORE INTO blobs VALUES (?,?,?)", self._pb)
        if self.fault:
            self.fault("mid_transaction", self.commits)
        if self._pa:
            cur.executemany("INSERT INTO alog VALUES (?,?,?)", self._pa)
        if self._pk:
            cur.executemany("INSERT OR REPLACE INTO kv VALUES (?,?,?)", self._pk)
        if self.fault:
            self.fault("before_commit", self.commits)
        cur.execute("COMMIT")
        self.commits += 1
        if self.fault:
            self.fault("after_commit", self.commits - 1)
        self._pb.clear(); self._pa.clear(); self._pk.clear()

    def load(self) -> None:
        for ns, d, data in self.db.execute("SELECT ns, d, data FROM blobs"):
            self.blobs[(ns, d)] = bytes(data)
        for tbl, data in self.db.execute("SELECT tbl, data FROM alog ORDER BY tbl, seq"):
            self.logs.setdefault(tbl, []).append(bytes(data))


class DurableEvidenceLog(EvidenceLog):
    def __init__(self, sk, pk, store: DurableStore, batch: int = 512):
        super().__init__(sk, pk, batch=batch, enabled=True)
        self.sink = store

    def append(self, rec):
        i = super().append(rec)
        self.sink.append("evidence", self.records[i], len(self.records[i]))
        return i

    def checkpoint(self, t_ms, force=False):
        ck = super().checkpoint(t_ms, force)
        if ck is not None:
            self.sink.append("checkpoint", ck, 200)
        return ck


def attach_durability(v: PBTIVerifier, store: DurableStore, persist_registry: bool = True) -> PBTIVerifier:
    """Persist evidence, checkpoints, registry slots and current values of a PBTI-family verifier through `store`
    (which must also be the verifier's blob store)."""
    if v.store is not store:
        raise ValueError("the verifier must use the durable store for its blobs")
    v.evidence = DurableEvidenceLog(v.evidence.sk, v.evidence.pk, store, batch=v.evidence.batch)
    add, remove = v.proc.add, v.proc.remove

    def durable_add(obs_id, aid, ts, pl, ref, ckey, order_key):
        add(obs_id, aid, ts, pl, ref, ckey, order_key)
        store.put("current", obs_id, ref, 48)

    def durable_remove(obs_id, cause):
        remove(obs_id, cause)
        store.put("current", obs_id, "removed:" + cause, 24)
    v.proc.add, v.proc.remove = durable_add, durable_remove
    if persist_registry:
        finish = v._finish

        def persisted_finish(ev, wire, disp, why, t_prev=0, ann=(), ns="q"):
            r = finish(ev, wire, disp, why, t_prev, ann, ns)
            eid = ev.get("eid")
            if eid is not None:
                for key in (tuple(eid), (eid[0], eid[1], eid[2] - 1)):
                    s = v.reg.slots.get(key)
                    if s is not None:
                        store.put("slot", key, [s.state(), s.tainted, sorted(s.versions), sorted(s.implied or ())], 96)
            return r
        v._finish = persisted_finish
    return v


def make_durable_pbti(trust, policy, vkeys, path: str, cfg=None, synchronous: str = "NORMAL", fresh: bool = True):
    store = DurableStore(path, synchronous=synchronous, fresh=fresh)
    v = PBTIVerifier(trust, policy, vkeys, store=store, cfg=cfg)
    return attach_durability(v, store), store


def _readmissions(recs: list) -> set:
    """Indices of the receipts that a release wrote when it re-ran admission (PBTIVerifier._release logs that receipt
    directly before the REVIEW record, with the case's wire digest and the review time).  They are not deliveries: the
    replayed review writes them again, and replaying one as a delivery adds a record (another Merkle root) and, for a log
    written by another implementation version, can create a case the verifier would have refused."""
    out = set()
    for i in range(len(recs) - 1):
        a, b = recs[i], recs[i + 1]
        if a.get("type") != "REVIEW" and b.get("type") == "REVIEW" and str(b.get("outcome", "")).startswith("RELEASE") \
                and b.get("case") == a.get("w") and b.get("t") == a.get("t"):
            out.add(i)
    return out


def replay_records(v: PBTIVerifier, records, blob) -> None:
    """Feed evidence records (bytes) to a verifier: receipts through ingest, reviews through the review workflow.  A
    replayed review must reach the outcome the log recorded; otherwise recovery stops (the release-evidence policy, the
    witness or the implementation version differs from the one that wrote the log)."""
    recs = [json.loads(raw) for raw in records]
    skip = _readmissions(recs)
    for i, d in enumerate(recs):
        if i in skip:
            continue
        if d.get("type") == "REVIEW":
            v.open_review(d["case"], d["reviewer"], d["t"])
            got = v.apply_review({"case": d["case"], "reviewer": d["reviewer"], "rkid": d["rkid"], "decision": d["decision"],
                                  "reason": d["release_reason"], "snapshot": d["evidence"], "t": d["t"],
                                  "sig": d["rsig"]}, d["t"])["outcome"]
            if got != d["outcome"]:
                raise RuntimeError(f"replay diverged at record {i}: the review of case {str(d['case'])[:12]} gave {got}, the log "
                                   f"has {d['outcome']} (another release-evidence policy, witness or implementation version?)")
            continue
        v.ingest(blob(d["w"]), d["t"], {"tid": d.get("tid")})


def recover(path: str, trust, policy, vkeys, cfg=None, *, release_evidence: str = "discretionary", witness=None,
            compromise_low=None):
    """Open an existing database after a crash and rebuild the verifier from the durable evidence log.
    Returns (verifier attached to a fresh in-memory store, loaded durable store).  The release-evidence policy, the
    witness and the compromise bounds are configuration of the deployment, not of the log: pass the ones the verifier ran
    with (as the offline auditor does); a review that then decides differently from the recorded one stops recovery."""
    store = DurableStore(path, fresh=False)
    store.load()
    v = PBTIVerifier(trust, policy, vkeys, cfg=cfg)
    v.release_evidence = release_evidence
    v.witness = witness
    v.compromise_low = dict(compromise_low or {})

    def blob(w):
        b = store.get_blob("raw", w) or store.get_blob("q", w)
        if b is None:
            raise RuntimeError(f"evidence record without durable input {w}")
        return b
    replay_records(v, store.rows("evidence"), blob)
    return v, store
