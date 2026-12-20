"""AUD-12 correction: no statement received under a not-yet-valid key may become authoritative, in either direction, and
the legitimate release path under a revoked key must stay available."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "experiments" / "v11"))

import aud12_exhaustive as X      # noqa: E402
import aud12_minimal as M          # noqa: E402


def test_not_yet_valid_statements_are_rejected_and_never_releasable():
    res = M.run()
    for case in M.NOT_YET_VALID_AT_RECEIPT:
        assert res[case]["disposition"] == "REJECT", (case, res[case])
        assert res[case]["reason"].startswith("KEY_NOT_YET_VALID"), (case, res[case])
        assert not res[case]["authoritative"], (case, res[case])


def test_revoked_buffered_release_path_is_unchanged():
    r = M.run()["D"]
    assert r["disposition"] == "QUARANTINE" and r["authoritative"], r


def test_exhaustive_enumeration(tmp_path):
    # every authoritative statement was received with both keys valid, and nothing exceeds the specification
    # (random traces do not reach this release path, so they are not used here)
    assert X.main(str(tmp_path / "exhaustive.json")) == 0
