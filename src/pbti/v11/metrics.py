"""Horizon-, sustained-availability- and tail-metrics computed from a finished run's authoritative-state log
(E11-03, E11-04; Reviewer 2 points 11, 12, 14, minor 4).

For a horizon H (virtual ms from the start of production) only transitions up to H are used.  Every legitimate
gateway-accepted observation's unavailability from first acceptance to H is split into four disjoint parts that sum to
its withheld time:
  delay        before first availability, for observations authoritative at H;
  interrupted  interruptions after first availability, for observations authoritative at H;
  lost_after   all withheld time of observations that were available at some point but not at H;
  never        all withheld time of observations never available by H.
"delay + interrupted" equals the paper's W_delay and "lost_after + never" its W_loss.  "Lost" means not
authoritative at H, not permanently unrecoverable.
"""
from __future__ import annotations

from collections import Counter

from ..temporal import _measure, _union, intervals_from_log

ORIGINAL_DEADLINE_MS = 5_000


def legit_population(world, pair_keys: bool = False) -> list:
    """Same population as temporal.temporal_metrics.  pair_keys=True re-keys identities for pair-level logs."""
    out = []
    for rec in world.truth:
        o = rec["o"]
        if not o.meta.get("gw_accepted"):
            continue
        eids = o.meta.get("eids") or []
        if pair_keys:
            pairs = {((tuple(e), rec["ck"]), rec["ck"]) for e in eids}
        else:
            pairs = {(tuple(e), rec["ck"]) for e in eids}
        out.append({"pairs": pairs, "t_prod": rec["t"], "t_acc": o.meta.get("t_acc", rec["t"]), "ck": rec["ck"]})
    return out


def state_at(log: list, h_ms: int) -> set:
    """Authoritative (key, content) pairs after every transition up to and including h_ms.  A pair that becomes
    authoritative exactly at h_ms (e.g. released by the last review tick) has no interval but is authoritative."""
    cur: dict = {}
    for (t, key, _old, new, *_rest) in log:
        if t > h_ms:
            continue
        if new is None:
            cur.pop(key, None)
        else:
            cur[key] = new
    return set(cur.items())


def horizon_metrics(log: list, legit: list, h_ms: int) -> dict:
    iv = intervals_from_log([e for e in log if e[0] <= h_ms], h_ms)["iv"]
    final = state_at(log, h_ms)
    pop = [o for o in legit if o["t_acc"] <= h_ms]
    reach = Counter(o["ck"] for o in pop)
    legit_pairs = set()
    for o in legit:                       # classification uses every legitimate pair, as temporal.compute does
        legit_pairs |= o["pairs"]
    legit_cks = {o["ck"] for o in legit}
    nl = {p: v for p, v in iv.items() if p not in legit_pairs}
    nl_ms = [_measure(v, 0, h_ms) for v in nl.values()]
    auth_end = Counter(ck for _, ck in final)
    o1 = sum(c for ck, c in auth_end.items() if ck not in legit_cks)
    o2 = sum(reach[ck] - min(auth_end[ck], reach[ck]) for ck in reach)
    d = dict(delay=0, interrupted=0, lost_after=0, never=0)
    av5 = av5s = wd_transient = wd_final = 0
    for o in pop:
        u = _union([x for p in o["pairs"] for x in iv.get(p, ())])
        t_acc = o["t_acc"]
        withheld = (h_ms - t_acc) - _measure(u, t_acc, h_ms)
        at_end = bool(o["pairs"] & final)
        if not u:
            d["delay" if at_end else "never"] += withheld
            continue
        first = u[0][0]
        if first - o["t_prod"] <= ORIGINAL_DEADLINE_MS:
            av5 += 1
            if len(u) == 1 and at_end:
                av5s += 1
        if at_end:
            before = max(0, first - t_acc)
            d["delay"] += before
            d["interrupted"] += withheld - before
            wd_transient += len(u) > 1
        else:
            d["lost_after"] += withheld
            wd_final += 1
    n = max(1, len(pop))
    s = 1000.0 * n
    nl_ms.sort()
    return {"n": len(pop), "W": sum(d.values()) / s, "W_delay": d["delay"] / s, "W_interrupted": d["interrupted"] / s,
            "W_lost_after": d["lost_after"] / s, "W_never": d["never"] / s, "NLX": sum(nl_ms) / 1000.0,
            "O1": o1, "O2": o2, "AV5": av5 / n, "AV5S": av5s / n, "WD_transient": wd_transient, "WD_final": wd_final,
            "NL_pairs_ever": len(nl), "NL_max_s": (nl_ms[-1] / 1000.0) if nl_ms else 0.0,
            "NL_p95_s": (nl_ms[min(len(nl_ms) - 1, int(0.95 * len(nl_ms)))] / 1000.0) if nl_ms else 0.0}
