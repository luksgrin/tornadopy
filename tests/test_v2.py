"""v2 note scheme: deposits and domain separation."""
import pytest

from tornadopy import mimc, v2
from tornadopy.legacy import crypto
from tornadopy.curves import CURVES, get_curve
from tornadopy.merkle import MerkleTree


@pytest.mark.parametrize("cid", sorted(CURVES))
def test_domain_separation(cid):
    n, s = 123456789, 987654321
    tree = v2.hash_left_right(n, s, cid)
    commitment = v2.commitment_hash(n, s, cid)
    assert len({tree, commitment, v2.nullifier_hash(n, cid)}) == 3
    # same inputs, only the key differs
    assert commitment == mimc.mimc_sponge((n, s), k=1, curve=cid)[0]
    assert tree == mimc.mimc_sponge((n, s), k=0, curve=cid)[0]
    # nullifierHash != sponge of the nullifier in the tree/commitment domain
    assert v2.nullifier_hash(n, cid) not in (
        mimc.mimc_sponge((n,), k=0, curve=cid)[0],
        mimc.mimc_sponge((n,), k=1, curve=cid)[0],
    )


@pytest.mark.parametrize("cid", sorted(CURVES))
def test_create_deposit(cid):
    d = v2.create_deposit(curve=cid)
    r = get_curve(cid).scalar_field
    assert d["curve"] == cid
    assert 0 <= d["nullifier"] < 2 ** 248 and 0 <= d["secret"] < 2 ** 248
    assert d["commitment"] == v2.commitment_hash(d["nullifier"], d["secret"], cid) < r
    assert d["nullifierHash"] == v2.nullifier_hash(d["nullifier"], cid) < r
    assert d["commitmentHex"] == "0x" + format(d["commitment"], "064x")
    assert d["preimage"] == d["nullifier"].to_bytes(31, "little") + d["secret"].to_bytes(31, "little")
    # deterministic given nullifier/secret
    again = v2.create_deposit(d["nullifier"], d["secret"], curve=cid)
    assert again["commitment"] == d["commitment"]
    with pytest.raises(ValueError):
        v2.create_deposit(2 ** 248, 1, curve=cid)


def test_curves_give_different_notes():
    a = v2.create_deposit(1, 2, curve="bn254")
    b = v2.create_deposit(1, 2, curve="bls12-381")
    assert a["commitment"] != b["commitment"]
    assert a["nullifierHash"] != b["nullifierHash"]


def test_v2_differs_from_legacy_pedersen():
    d = v2.create_deposit(1, 2, curve="bn254")
    legacy = crypto.create_deposit(1, 2)
    assert d["commitment"] != legacy["commitment"]


def test_withdraw_inputs_shape():
    d = v2.create_deposit(curve="bls12-381")
    tree = MerkleTree(20, [7, d["commitment"]], curve="bls12-381")
    inp = v2.withdraw_inputs(d, tree, 1, recipient=0xBEEF, fee=3)
    assert v2.public_inputs(inp) == [tree.root(), d["nullifierHash"], 0xBEEF, 0, 3, 0]
    assert len(inp["pathElements"]) == len(inp["pathIndices"]) == 20
    with pytest.raises(ValueError):
        v2.withdraw_inputs(d, MerkleTree(20, [d["commitment"]], curve="bn254"), 0, recipient=1)
