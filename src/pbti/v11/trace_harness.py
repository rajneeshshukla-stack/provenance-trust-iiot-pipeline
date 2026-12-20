"""Execute an abstract admission trace (format in research/V11/oracle/TRACE_FORMAT.md) on a real verifier with real
Ed25519 signatures.  Used for the release-time authorization traces (E11-06) and for differential testing against the
specification-derived oracle (E11-13).  Credentials use exact millisecond validity (no X.509 second truncation)."""
from __future__ import annotations

from ..canonical import canonical_bytes
from ..crypto import b64u, keypair_from_seed, ub64u
from ..envelope import LogicalObs, pbti_content_digest, pbti_obs_dict, pbti_sign_obs, pbti_wire
from ..identity import TrustRegistry
from ..policy import PolicyStore
from ..review import RELEASABLE, AutoReviewer, sign_decision
from ..verifier import PBTIVerifier, VerifierConfig

SEED = b"pbti-v11-trace"
SCHEMA = "telemetry.v1"


def wid_of(gid: str) -> str:
    return f"spiffe://plant-a.example/{gid}"


class TraceRun:
    def __init__(self, trace: dict, factory=None):
        self.trace = trace
        self.trust = TrustRegistry(SEED, use_x509=False)
        self.sk = {}
        for kid, k in trace["keys"].items():
            sk, pk = keypair_from_seed(SEED, kid)
            self.sk[kid] = sk
            subject = k["owner"] if k["kind"] == "device" else wid_of(k["owner"])
            self.trust.issue(kid, k["kind"], subject, pk, k["nbf"], k["exp"])
        rv = trace.get("reviewer")                 # optional validity window of the reviewer's credential (ms)
        rid, rkid, rsk = AutoReviewer.provision(self.trust, SEED, **({"nbf_ms": rv["nbf"], "exp_ms": rv["exp"]} if rv else {}))
        self.reviewer, self.rkid, self.rsk = rid, rkid, rsk
        self.devices = trace["devices"]
        doc = {"devices": {d: {"assets": [v["asset"]], "origin": "device" if v["signing"] else "gateway",
                               "schemas": [SCHEMA], "active": v.get("active", True)} for d, v in self.devices.items()},
               "workloads": {wid_of(g): {"relay": list(v["relay"]), "active": True} for g, v in trace["gateways"].items()},
               "reviewers": {rid: {"may_release": list(RELEASABLE), "active": True}},
               "params": dict(trace["params"])}
        self.policy = PolicyStore(doc, 0)
        vkeys = keypair_from_seed(SEED, "verifier-evidence-key")
        factory = factory or (lambda t, p, v: PBTIVerifier(t, p, v, cfg=VerifierConfig()))
        self.v = factory(self.trust, self.policy, vkeys)
        self.v.release_evidence = trace.get("release_evidence", "discretionary")
        self.obs: dict = {}
        self.wire: dict = {}

    def message(self, e: dict) -> bytes:
        prev = None
        if e.get("prev_msg") is not None:
            if e["prev_msg"] not in self.obs:          # named predecessor not yet encoded: encode it (deterministic)
                self.message(next(m for m in self.trace["events"] if m.get("id") == e["prev_msg"]))
            prev = b64u(pbti_content_digest(self.obs[e["prev_msg"]]))
        o = LogicalObs(e["did"], e["aid"], e["ep"], e["seq"], e["ts"], SCHEMA, {"v": e["value"]}, e["id"], prev)
        obs, osig = pbti_sign_obs(o, self.sk[e["origin_key"]], e["origin_key"])
        self.obs[e["id"]] = obs
        tamper = e.get("tamper")
        if tamper == "origin_sig":
            osig = bytes([osig[0] ^ 1]) + osig[1:]
        wire = pbti_wire(obs, osig, wid_of(e["gateway"]), e["relay_key"], self.sk[e["relay_key"]], e["ts"], e["mode"])
        if tamper in ("relay_sig", "binding"):
            import json
            m = json.loads(wire)
            if tamper == "relay_sig":
                sig = ub64u(m["rsig"])
                m["rsig"] = b64u(bytes([sig[0] ^ 1]) + sig[1:])
            else:                                    # relay statement re-signed over a different observation digest
                m["rel"]["odig"] = b64u(b"\x00" * 32)
                from ..crypto import DOMAIN_REL, sign
                m["rsig"] = b64u(sign(self.sk[e["relay_key"]], DOMAIN_REL, canonical_bytes(m["rel"])))
            wire = canonical_bytes(m)
        self.wire[e["id"]] = wire
        return wire

    def review(self, mid: str, t: int) -> str:
        v = self.v
        v.advance(t)
        from ..crypto import sha256_hex
        wd = sha256_hex(self.wire[mid])
        case = v.qcases.get(wd)
        if case is None or case["state"] != "QUARANTINED":
            return "NO_CASE"
        if case["reason"] not in RELEASABLE:       # the policy authorizes no reviewer for this reason
            return "REFUSED:NOT_RELEASABLE"
        snap = v.open_review(wd, self.reviewer, t)
        if snap is None:
            return "NO_CASE"
        d = sign_decision({"case": wd, "reviewer": self.reviewer, "rkid": self.rkid, "decision": "RELEASE",
                           "reason": "MANUAL_RELEASE", "snapshot": snap, "t": t}, self.rsk)
        out = v.apply_review(d, t)["outcome"]
        return "RELEASED" if out.startswith("RELEASED") else "REFUSED:" + out

    def run(self) -> dict:
        disp, why, reviews = {}, {}, {}
        for i, e in enumerate(self.trace["events"]):
            t = e["t"]
            if e["type"] == "msg":
                r = self.v.ingest(self.message(e), t, {"tid": wid_of(e["gateway"])})
                disp[e["id"]], why[e["id"]] = r.disp, r.why
            elif e["type"] == "revoke":
                self.v.advance(t)
                self.trust.revoke(e["key"], t, e.get("t_comp"), "trace")
            elif e["type"] == "policy":
                self.v.advance(t)
                doc = dict(self.policy.current().doc)
                doc["workloads"] = dict(doc["workloads"])
                doc["workloads"][wid_of(e["gateway"])] = {"relay": list(e["relay"]), "active": True}
                self.policy.update(doc, t)
            elif e["type"] == "deactivate":
                self.v.advance(t)
                doc = dict(self.policy.current().doc)
                doc["devices"] = dict(doc["devices"])
                doc["devices"][e["did"]] = dict(doc["devices"][e["did"]], active=False)
                self.policy.update(doc, t)
            elif e["type"] == "review":
                reviews[str(i)] = self.review(e["message"], t)
            else:
                raise ValueError(e["type"])
        self.v.finalize(self.trace["end_t"])
        auth = []
        for key, s in self.v.reg.slots.items():
            if self.v.is_authoritative(key, s) and s.obs_first is not None:
                auth.append([key[0], key[1], key[2], s.obs_first["pl"]["v"]])
        return {"dispositions": disp, "reasons": why, "reviews": reviews, "authoritative": sorted(auth)}
