"""V11 scenarios (registered into pbti.scenarios.SCENARIOS at import), built from the unchanged testbed.

V11_W_hetero     S05 attacks; device rates 10, 2, 1, 1, 0.5, 0.2 Hz within every cell
V11_W_bursty     S05 attacks; every device produces at 5 Hz for 10 s, then is silent for 20 s (phase per cell)
V11_W_outage     S05 attacks; all four gateway uplinks cut 100-220 s together with 2 % message loss
V11_W_multifork  forks on eight feeds: back- and front-running equivocation and gap-fill on every cell
V11_W_onefork    a single 3 s equivocation episode on two feeds, no other fault
V11_REV_*        revocation with data still buffered at the gateway (cell 4 partitioned 60-230 s; keys of two
                 devices and the gateway compromised at 120 s, revoked at 200 s, re-keyed at 205 s):
                 benign       no release-condition exploit
                 exploit      the gateway attacker replaces buffered post-compromise data with a chained forgery
                              whose self-asserted timestamps precede the compromise time
                 understated  as exploit, but the keys were really taken at 90 s (declared time still 120 s), so the
                              attacker forges from 90 s and has each forgery time-stamped by the witness
V11_IMP          consistent or leaky impersonation of two devices; cfg imp_dur_ms, imp_q (probability that the
                 genuine version also reaches the verifier), imp_consistent
"""
from __future__ import annotations

from pbti import scenarios as S
from pbti.attacks import craft, obs_from_item
from pbti.canonical import canonical_bytes
from pbti.crypto import b64u, keypair_from_seed, sha256
from pbti.envelope import LogicalObs, pbti_content_digest, pbti_obs_dict, pbti_parse, pbti_sign_obs
from pbti.sim import FAR
from pbti.timewitness import TimeWitness

T_COMP, T_REV, T_REKEY = 120_000, 200_000, 205_000
T_TRUE_UNDERSTATED = 90_000
PART_DOWN, PART_UP = 60_000, 230_000


# ----------------------------------------------------------------------------- workload diversity
def _reschedule(w, fn, period_of):
    """Replace the queued production events (fn and period) of a freshly built world."""
    q = []
    for (t, n, f, args) in w.q:
        if getattr(f, "__func__", None) is type(w)._produce:
            d, gw, _ = args
            args = (d, gw, period_of(d))
            f = fn
        q.append((t, n, f, args))
    w.q[:] = q


def W_hetero():
    over, base = S.S05_stolen_key()

    def setup(w):
        rates = [10.0, 2.0, 1.0, 1.0, 0.5, 0.2]
        periods = {d.did: int(1000 / rates[d.j - 1]) for g in w.gateways for d in g.devices}
        orig = w._produce

        def produce(d, gw, period):
            orig(d, gw, periods[d.did])
        w._produce = produce
        _reschedule(w, produce, lambda d: periods[d.did])
        base(w)
    return over, setup


def W_bursty():
    over, base = S.S05_stolen_key()

    def setup(w):
        orig = w._produce

        def produce(d, gw, period):
            phase = (w.now + 7_500 * (d.g - 1)) % 30_000
            if phase >= 10_000:
                if w.now < w.cfg.duration_ms:
                    w.at(w.now + period, w._produce, d, gw, period)
                return
            orig(d, gw, period)
        w._produce = produce
        _reschedule(w, produce, lambda d: 200)
        base(w)
    return over, setup


def W_outage():
    over, base = S.S05_stolen_key()
    over = dict(over, net=S.NetConfig(p_loss=0.02))

    def setup(w):
        for g in range(1, 5):
            w.partition(g, 100_000, 220_000)
        base(w)
    return over, setup


def W_multifork():
    def setup(w):
        for g in w.gateways:
            sig = [d for d in g.devices if not d.legacy]
            w.hooks_deliver.append(S.EquivocationHook({sig[0].did}, 0.10, 30_000, 270_000, "equivocation-back"))
            w.hooks_deliver.append(S.EquivocationHook({sig[1].did}, 0.05, 30_000, 270_000, "equivocation-front",
                                                      front=True))
            w.hooks_deliver.append(S.GapFillHook({sig[2].did}, 0.05, 30_000, 270_000))
    return {}, setup


def W_onefork():
    """One brief fork episode on two feeds and nothing else: isolates the hold and resume rule after a transient
    conflict (cells 1 and 4, one signing device each, every message in 60-63 s equivocated)."""
    def setup(w):
        for g in (w.gateways[0], w.gateways[3]):
            d = [x for x in g.devices if not x.legacy][0]
            w.hooks_deliver.append(S.EquivocationHook({d.did}, 1.0, 60_000, 63_000, "equivocation-episode"))
    return {}, setup


# ----------------------------------------------------------------------------- revocation with buffered data
def _victims(w):
    return [d for d in w.gateways[3].devices if not d.legacy][:2]


def _forge_item(w, d, o, prev, ts, kid, sk, delta):
    f = LogicalObs(o.did, o.aid, o.ep, o.seq, ts, o.sch, dict(o.pl, temp_c=round(o.pl["temp_c"] + delta, 2)),
                   f"{w.arng.getrandbits(64):016x}", prev)
    obs, osig = pbti_sign_obs(f, sk, kid)
    return f, obs, osig


def _rev(mode: str):
    def make():
        def setup(w):
            g4 = w.gateways[3]
            victims = _victims(w)
            w.partition(4, PART_DOWN, PART_UP)
            old_wsk, old_wkid = g4.sk, g4.kid                      # the gateway key held by the attacker
            old = {d.did: (keypair_from_seed(w.seedb, d.kid)[0], d.kid) for d in victims}
            for d in victims:
                w.revoke(lambda d=d: f"dk:{d.did}:1", T_REV, T_COMP)
                w.rotate_device_key(d.did, T_REKEY)
            w.revoke(lambda: old_wkid, T_REV, T_COMP)
            w.at(T_REKEY, lambda: S._rekey_gateway(w, g4))
            chain: dict = {}
            t_from = {"benign": None, "exploit": T_COMP, "understated": T_TRUE_UNDERSTATED}[mode]
            if t_from is None:
                return
            vids = {d.did for d in victims}
            orig_accept = w._gw_accept

            def accept(gw, d, item, mode_=None):
                o = item[1] if isinstance(item, tuple) else item
                if d.did not in vids or not isinstance(item, tuple) or not (t_from <= w.now < T_REV):
                    return orig_accept(gw, d, item, mode_)
                # the compromised gateway swaps the device statement before buffering it
                prev = chain.get(d.did, item[2]["prev"])
                ts = T_TRUE_UNDERSTATED - 5_000 + (w.now - t_from) // 10 if mode == "understated" else \
                    T_COMP - 10_000 + (w.now - t_from) // 10
                sk, kid = old[d.did]
                f, obs, osig = _forge_item(w, d, o, prev, ts, kid, sk, 9.0)
                chain[d.did] = b64u(pbti_content_digest(obs))
                o.meta["gw_accepted"] = True                        # the genuine reading did reach the gateway
                o.meta.setdefault("t_acc", w.now)
                o.meta.setdefault("eids", []).append((obs["did"], obs["ep"], obs["seq"]))
                f.meta = {"t_prod": w.now, "forged": True}
                if w.sys.witness is not None and mode == "understated":
                    w.sys.witness.stamp(b64u(sha256(canonical_bytes(obs))), w.now)
                w.attack_log.append({"t": w.now, "type": "backdated-" + mode})
                orig_accept(gw, d, ("pbti", f, obs, osig), mode_)
            w._gw_accept = accept
            w._forge_old = (old_wsk, old_wkid)
        return {}, setup
    return make


# ----------------------------------------------------------------------------- impersonation boundary
def IMP():
    def setup(w):
        g4 = w.gateways[3]
        victims = {d.did for d in [x for x in g4.devices if not x.legacy][:2]}
        t0 = 100_000
        t1 = t0 + int(getattr(w.cfg, "imp_dur_ms", 80_000))
        q = float(getattr(w.cfg, "imp_q", 0.0))
        consistent = bool(getattr(w.cfg, "imp_consistent", True))
        chain: dict = {}

        def hook(world, gw, e, wire, meta, label):
            if label != "legit" or e is None:
                return None
            o = obs_from_item(e.item)
            if o.did not in victims or not (t0 <= world.now < t1):
                return None
            d = world.devices[o.did]
            g = world.gateways[d.g - 1]
            prev = chain.get(o.did, o.prev) if consistent else o.prev
            f = LogicalObs(o.did, o.aid, o.ep, o.seq, o.ts, o.sch, dict(o.pl, temp_c=round(o.pl["temp_c"] + 9.0, 2)),
                           f"{world.arng.getrandbits(64):016x}", prev)
            kid = e.item[2]["kid"]
            sk = keypair_from_seed(world.seedb, kid)[0]
            w2, m2 = craft(world, f, (sk, kid), g, (g.sk, g.kid))
            chain[o.did] = b64u(pbti_content_digest(pbti_obs_dict(f, kid)))
            world.attack_log.append({"t": world.now, "type": "impersonation"})
            if world.arng.random() < q:                      # the genuine version also arrives: contradiction
                world.at(world.now + 50, lambda: world.receive(w2, m2, "impersonation"))
                return None
            return w2, m2, "impersonation"
        w.hooks_deliver.append(hook)
    return {}, setup


V11 = {
    "V11_W_hetero": ("W1", "Heterogeneous device rates with S05 attacks", W_hetero),
    "V11_W_bursty": ("W2", "Bursty production with S05 attacks", W_bursty),
    "V11_W_outage": ("W4", "Correlated uplink outage of all cells with S05 attacks", W_outage),
    "V11_W_multifork": ("W5", "Forks on many feeds", W_multifork),
    "V11_W_onefork": ("W6", "One brief fork episode", W_onefork),
    "V11_REV_benign": ("R1", "Revocation with buffered data, no exploit", _rev("benign")),
    "V11_REV_exploit": ("R2", "Revocation with buffered data, backdating gateway attacker", _rev("exploit")),
    "V11_REV_understated": ("R3", "As R2 with understated compromise time", _rev("understated")),
    "V11_IMP": ("IMP", "Impersonation boundary", IMP),
}
S.SCENARIOS.update(V11)


# ----------------------------------------------------------------------------- per-run instrumentation
def instrument(scenario: str, w) -> None:
    """Witness deployment for the revocation scenarios: honest gateways submit each accepted statement digest to the
    witness (mode "local": reachable even during the uplink partition; "uplink": only while the uplink is up, so
    partitioned data are stamped at reconnection)."""
    if not scenario.startswith("V11_REV"):
        return
    if getattr(w.sys, "release_evidence", None) != "witness":
        return
    wit = TimeWitness(w.seedb, eps_ms=1_000)
    w.sys.witness = wit
    local = getattr(w.cfg, "witness_mode", "local") == "local"
    pending: dict = {}
    inner_accept = w._gw_accept

    def accept(gw, d, item, mode_=None):
        n = len(gw.buffer)
        inner_accept(gw, d, item, mode_)
        if len(gw.buffer) == n:
            return
        obs = pbti_parse(gw.buffer[-1].wire)[0]
        cd = b64u(sha256(canonical_bytes(obs)))
        if local or gw.link_up:
            wit.stamp(cd, w.now)
        else:
            pending.setdefault(gw.gid, []).append(cd)
    w._gw_accept = accept
    inner_send = w._try_send

    def try_send(gw):
        if gw.link_up and pending.get(gw.gid):
            for cd in pending.pop(gw.gid):
                wit.stamp(cd, w.now)
        inner_send(gw)
    w._try_send = try_send


def extra_results(scenario: str, w, r: dict) -> None:
    if not scenario.startswith("V11_REV"):
        return
    vids = {d.did for d in _victims(w)}
    g4_dids = {d.did for d in w.gateways[3].devices}
    auth = {ck for _, ck in w.sys.authoritative()}
    pre = [t for t in w.truth if t["did"] in g4_dids and PART_DOWN <= t["t"] < T_COMP and t["o"].meta.get("gw_accepted")]
    post = [t for t in w.truth if t["did"] in vids and T_COMP <= t["t"] < T_REV and t["o"].meta.get("gw_accepted")]
    r["rev_precomp_legit"] = len(pre)
    r["rev_precomp_recovered"] = sum(1 for t in pre if t["ck"] in auth)
    r["rev_postcomp_victim_legit"] = len(post)
    r["rev_forged_emitted"] = sum(1 for a in w.attack_log if a["type"].startswith("backdated"))
    wit = getattr(w.sys, "witness", None)
    if wit is not None:
        r["witness_submissions"], r["witness_refused"] = wit.submissions, wit.refused
