"""On-chain hashers and the v2 MerkleTreeWithHistory vs the Python implementation."""
import random

import boa
import pytest

from script import measure_v2_gas
from tornadopy import mimc, v2
from tornadopy.legacy import crypto
from tornadopy.curves import get_curve
from tornadopy.merkle import MerkleTree

from .conftest import REPO, deploy_hasher

V2_HARNESS = str(REPO / "tests" / "contracts" / "MerkleTreeV2Harness.vy")
LEGACY_HARNESS = str(REPO / "tests" / "contracts" / "LegacyMerkleTreeHarness.vy")


def b32(x: int) -> bytes:
    return x.to_bytes(32, "big")


def i(b: bytes) -> int:
    return int.from_bytes(b, "big")


def _samples(r, n=6, seed=0):
    rng = random.Random(seed)
    return [(0, 0), (1, 2), (r - 1, r - 1)] + [(rng.randrange(r), rng.randrange(r)) for _ in range(n)]


def test_legacy_hasher_matches_python(legacy_hasher):
    for xl, xr in _samples(crypto.FIELD_PRIME):
        assert legacy_hasher.MiMCSponge(xl, xr) == crypto.mimc_sponge(xl, xr)
        assert legacy_hasher.MiMCSponge(xl, xr) == mimc.mimc_feistel(xl, xr, 0, "bn254")


def test_v2_hasher_matches_python(curve, v2_hasher):
    for xl, xr in _samples(get_curve(curve).scalar_field):
        assert v2_hasher.MiMCSponge(xl, xr) == mimc.mimc_feistel(xl, xr, 0, curve)


@pytest.fixture(scope="module")
def v2_tree_factory():
    def make(curve, hasher, levels=20):
        return boa.load(V2_HARNESS, hasher.address, levels, get_curve(curve).scalar_field)

    return make


def test_v2_tree_zeros_and_constructor(curve, v2_hasher, v2_tree_factory):
    tree = v2_tree_factory(curve, v2_hasher)
    r = get_curve(curve).scalar_field
    zs = mimc.zeros(31, curve)
    assert tree.FIELD_SIZE() == r
    assert tree.ZERO_VALUE() == mimc.zero_value(curve) == zs[0]
    assert [i(tree.zeros(k)) for k in range(32)] == zs
    assert [i(tree.filledSubtrees(k)) for k in range(20)] == zs[:20]
    assert i(tree.roots(0)) == zs[19]  # legacy quirk preserved: roots[0] = zeros(levels - 1)
    with boa.reverts("Index out of bounds"):
        tree.zeros(32)
    a, b = 5, 7
    assert i(tree.hashLeftRight(v2_hasher.address, b32(a), b32(b))) == mimc.hash_left_right(a, b, curve)
    with boa.reverts("Left input is greater than field size"):
        tree.hashLeftRight(v2_hasher.address, b32(r), b32(0))


def test_v2_tree_root_matches_python(curve, v2_hasher, v2_tree_factory):
    tree = v2_tree_factory(curve, v2_hasher)
    leaves = []
    for n in range(7):
        leaf = v2.create_deposit(curve=curve)["commitment"]
        assert tree.insert(b32(leaf)) == n
        leaves.append(leaf)
        root = MerkleTree(20, leaves, curve=curve).root()
        assert i(tree.getLastRoot()) == root
        assert tree.isKnownRoot(b32(root))
    assert tree.netIndex() == 7
    assert not tree.isKnownRoot(b32(0))


def test_v2_tree_small_fills_up(curve, v2_hasher, v2_tree_factory):
    tree = v2_tree_factory(curve, v2_hasher, levels=2)
    leaves = [11, 22, 33, 44]
    for leaf in leaves:
        tree.insert(b32(leaf))
    assert i(tree.getLastRoot()) == MerkleTree(2, leaves, curve=curve).root()
    with boa.reverts("Merkle tree is full. No more leaves can be added"):
        tree.insert(b32(55))


def test_v2_bn254_tree_equals_legacy_tree(legacy_hasher):
    """For BN254 the v2 tree is the legacy tree: same hasher, same zeros, same roots."""
    v2_hasher = deploy_hasher(v2.hasher_bytecode_path("bn254"))
    new = boa.load(V2_HARNESS, v2_hasher.address, 20, get_curve("bn254").scalar_field)
    old = boa.load(LEGACY_HARNESS, legacy_hasher.address, 20)
    assert [new.zeros(k) for k in range(32)] == [old.zeros(k) for k in range(32)]
    assert new.getLastRoot() == old.getLastRoot()
    for leaf in (1, 2, 3, crypto.create_deposit()["commitment"]):
        new.insert(b32(leaf))
        old.insert(b32(leaf))
        assert new.getLastRoot() == old.getLastRoot()


def test_gas_vs_legacy():
    res = measure_v2_gas.measure()
    legacy = res["legacy (bn254)"]
    print()
    for name, row in res.items():
        print(name, row)
    for name, row in res.items():
        # same hasher bytecode, so hashing costs the same up to a few gas of glue
        assert row["hashLeftRight"] <= legacy["hashLeftRight"] * 1.01
        assert row["insert (typical)"] <= legacy["insert (typical)"] * 1.01
