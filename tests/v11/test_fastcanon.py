import math
import random

import pytest

from pbti import canonical
from pbti.v11 import fastcanon


def rand_value(rng, depth=0):
    kinds = ["int", "float", "str", "bool", "none"] + (["list", "dict"] if depth < 3 else [])
    k = rng.choice(kinds)
    if k == "int":
        return rng.choice([0, 1, -1, 2 ** 53, -(2 ** 53), rng.randrange(-10 ** 12, 10 ** 12)])
    if k == "float":
        return rng.choice([0.0, -0.0, 1.0, 5e-7, 1e21, 1e-6, 123456789.125, rng.uniform(-1e9, 1e9),
                           rng.random() * 10 ** rng.randrange(-30, 30), round(rng.uniform(-100, 100), 3)])
    if k == "str":
        alphabet = ["a", "Z", "0", " ", "\"", "\\", "\n", "\t", "\x00", "\x1f", "é", "Ω", "中", "\U0001F600",
                    " ", " ", "/", "<", "\x7f"]
        return "".join(rng.choice(alphabet) for _ in range(rng.randrange(0, 12)))
    if k == "bool":
        return rng.random() < 0.5
    if k == "none":
        return None
    if k == "list":
        return [rand_value(rng, depth + 1) for _ in range(rng.randrange(0, 4))]
    return {rand_value_key(rng): rand_value(rng, depth + 1) for _ in range(rng.randrange(0, 5))}


def rand_value_key(rng):
    return "".join(rng.choice(["a", "b", "z", "é", "｡", "\U00010000", "_", "0", "\""]) for _ in range(rng.randrange(0, 4)))


def test_byte_identical_on_random_documents():
    rng = random.Random(1234)
    for _ in range(40_000):
        v = rand_value(rng)
        assert fastcanon.fast_canonical_str(v) == fastcanon._REFERENCE(v), v


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, 2 ** 53 + 1, {1: "a"}, {1, 2}, object()])
def test_same_rejections(bad):
    with pytest.raises((ValueError, TypeError)) as ref:
        fastcanon._REFERENCE(bad)
    with pytest.raises(type(ref.value)):
        fastcanon.fast_canonical_str(bad)


def test_install_roundtrip():
    fastcanon.install()
    try:
        assert canonical.canonical_bytes({"b": 1, "a": [1.5, "x"]}) == b'{"a":[1.5,"x"],"b":1}'
    finally:
        fastcanon.uninstall()
    assert canonical.canonical_str is fastcanon._REFERENCE
