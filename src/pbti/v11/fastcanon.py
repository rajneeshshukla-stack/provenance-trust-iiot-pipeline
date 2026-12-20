"""Opt-in accelerator for the RFC 8785 canonicaliser (pbti/canonical.py).

The reference implementation spends most of a virtual-time run in json.dumps() for individual strings.  This version
produces byte-identical output by calling the C string encoder directly (the same escaping json.dumps uses with
ensure_ascii=False) and caching the encoded form of object keys.  Number formatting is delegated to the reference
function.  Used only by V11 campaign runners (never for the baseline re-execution); equivalence is checked by
tests/v11/test_fastcanon.py and by a row-identical campaign slice (results/v11/fastcanon_equivalence.json).
"""
from __future__ import annotations

from json.encoder import encode_basestring

from .. import canonical as _c

_REFERENCE = _c.canonical_str
_number = _c._number
_keys: dict[str, str] = {}
_order: dict[str, bytes] = {}


def fast_canonical_str(o) -> str:
    t = type(o)
    if t is str:
        return encode_basestring(o)
    if t is int:
        if -9007199254740992 <= o <= 9007199254740992:
            return str(o)
        return _number(o)                      # raises exactly like the reference
    if t is float:
        return _number(o)
    if o is None:
        return "null"
    if o is True:
        return "true"
    if o is False:
        return "false"
    if t is dict:
        for k in o:
            if not isinstance(k, str):
                raise TypeError("object keys must be strings")
        for k in o:
            if k not in _order:
                _order[k] = k.encode("utf-16-be")
                _keys[k] = encode_basestring(k) + ":"
        return "{" + ",".join([_keys[k] + fast_canonical_str(o[k]) for k in sorted(o, key=_order.__getitem__)]) + "}"
    if t is list or t is tuple:
        return "[" + ",".join([fast_canonical_str(v) for v in o]) + "]"
    return _REFERENCE_DISPATCH(o)


def _REFERENCE_DISPATCH(o) -> str:
    """Subclasses of the JSON types and unsupported types follow the reference rules (including its errors)."""
    if isinstance(o, str):
        return encode_basestring(o)
    if isinstance(o, (int, float)):
        return _number(o)
    if isinstance(o, (list, tuple)):
        return "[" + ",".join([fast_canonical_str(v) for v in o]) + "]"
    if isinstance(o, dict):
        return fast_canonical_str(dict(o))
    raise TypeError(f"type {type(o).__name__} cannot be canonicalized")


def install() -> None:
    _c.canonical_str = fast_canonical_str


def uninstall() -> None:
    _c.canonical_str = _REFERENCE


def installed() -> bool:
    return _c.canonical_str is fast_canonical_str
