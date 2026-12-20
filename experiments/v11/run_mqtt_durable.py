#!/usr/bin/env python3
"""The unchanged MQTT/TLS end-to-end harness (experiments/run_mqtt_e2e.py) with durable PBTI evidence (AUD-01).

The harness is imported and only two names it resolves at run time are replaced: the SQLite store class (to one that
also persists evidence, checkpoints, registry and current values) and make_system (to attach that persistence to
PBTI).  Child roles are re-launched through this file so the replacement applies to the verifier process.  Set
PBTI_PERSIST=blobs to reproduce the historical blob-only persistence.  Broker acknowledgements still precede the
commit, as in the original harness.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "experiments"))

import pbti.realtime as realtime          # noqa: E402
import pbti.store as store_mod            # noqa: E402
from pbti.v11.durable import DurableStore, attach_durability  # noqa: E402
import run_mqtt_e2e as harness            # noqa: E402

_make_system = realtime.make_system


def make_system(name, trust, policy, vkeys, store=None, profile=False):
    v = _make_system(name, trust, policy, vkeys, store=store, profile=profile)
    if name == "PBTI" and isinstance(store, DurableStore) and os.environ.get("PBTI_PERSIST", "full") == "full":
        attach_durability(v, store)
    return v


def install():
    realtime.make_system = make_system
    store_mod.SQLiteStore = DurableStore
    harness.__file__ = __file__           # the orchestrator re-launches child roles with this wrapper


if __name__ == "__main__":
    if "--role" not in sys.argv:                        # orchestrator: databases and PKI go to the temporary directory
        import tempfile
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import env_preflight
        env_preflight.require_disk_backed(tempfile.gettempdir())
    install()
    harness.main()
