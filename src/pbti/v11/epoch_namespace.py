"""Namespace-aware epoch staleness (audit finding AUD-05).

PBTI gives legacy devices an epoch namespace per attesting gateway (ep = 1000*g + boot) but checks staleness against
the numerically largest epoch of the device, so data from a lower-numbered gateway look stale after a handover.  This
variant compares a gateway-attested epoch only with epochs of the same namespace.  Not used by any evaluated campaign.
"""
from __future__ import annotations

from ..verifier import PBTIVerifier

NS = 1000


class NamespacedEpochPBTI(PBTIVerifier):
    def _history(self, ev, wire, obs, rel, cb_obs, wid, kid, wkid, t, params, ann, waive=frozenset()):
        st = self.reg.streams.get(obs["did"])
        if st is None or obs["ep"] < NS:
            return super()._history(ev, wire, obs, rel, cb_obs, wid, kid, wkid, t, params, ann, waive)
        saved = st.max_ep
        st.max_ep = max((e for e in st.epochs if e // NS == obs["ep"] // NS), default=-1)
        try:
            return super()._history(ev, wire, obs, rel, cb_obs, wid, kid, wkid, t, params, ann, waive)
        finally:
            st.max_ep = max(saved, st.max_ep)
