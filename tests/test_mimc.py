"""Curve-parameterised MiMCSponge vs the legacy BN254 implementation."""
import json
import random
import re

import pytest

from script import gen_v2_artifacts as gen
from tornadopy import mimc
from tornadopy.legacy import crypto
from tornadopy.curves import BLS12_381, BN254, CURVES, DEFAULT_CURVE, get_curve
from tornadopy.merkle import MerkleTree

from .conftest import REPO

# Outputs of the *unmodified* legacy crypto.py / merkle.py (captured on master
# before the generic MiMC existed): the refactor must not move them.
LEGACY_GOLDEN = {
    "mimc_sponge(1, 2)": (
        18635233944808208882966072806738683940518399005033812161015824420796221493526,
        19140941253229475753487820384337024263930106104819057875453076717944303574361,
    ),
    "mimc_sponge(0, 0)": (
        14543742788565021628577424853847564376151732847602780516906950225481254681152,
        21165881269406212375659499083070944693027168220143204011932538650149052385959,
    ),
    "hash_left_right(1, 2)": 19814528709687996974327303300007262407299502847885145507292406548098437687919,
    "hash_left_right(Z, Z)": 16923532097304556005972200564242292693309333953544141029519619077135960040221,
    "_mimc_feistel(5, 7, 3)": (
        13986253763160944916595985524958295794167598492542856670818902169525386193032,
        14668451754006657772064291062005209562246231125456835244602373580631430245395,
    ),
    "MerkleTree(20, [1..5]).root()": 10894114695301286167584690769534390299722097888629758484993940021677274863769,
}


def _legacy_zeros_table():
    """The hard-coded zero subtree table of contracts/legacy/LegacyMerkleTreeWithHistory.vy."""
    src = (REPO / "contracts" / "legacy" / "LegacyMerkleTreeWithHistory.vy").read_text()
    found = re.findall(r"if i == (\d+): return (0x[0-9a-f]{64})", src)
    table = {int(i): int(h, 16) for i, h in found}
    assert sorted(table) == list(range(32))
    return [table[i] for i in range(32)]


def test_registry():
    assert DEFAULT_CURVE == "bls12-381"
    assert get_curve("bn254") is BN254
    assert BN254.scalar_field == crypto.FIELD_PRIME
    assert BLS12_381.scalar_field == 0x73EDA753299D7D483339D80809A1D80553BDA402FFFE5BFEFFFFFFFF00000001
    with pytest.raises(ValueError):
        get_curve("secp256k1")


@pytest.mark.parametrize("cid", sorted(CURVES))
def test_parameters_sound(cid):
    r = get_curve(cid).scalar_field
    mimc.check_parameters(cid)
    assert mimc.required_rounds(r) == 220 == mimc.NROUNDS
    assert 5 ** 109 < r <= 5 ** 110
    cts = mimc.round_constants(cid)
    assert len(cts) == 220 and cts[0] == 0 and cts[219] == 0
    assert all(0 <= c < r for c in cts)


def test_unsound_field_rejected():
    from tornadopy.curves import Curve

    # 11 - 1 = 10 is divisible by 5: x^5 is not a permutation.
    with pytest.raises(ValueError, match="permutation"):
        mimc.check_parameters(Curve("toy", 11, "toy"))
    # A field needing more rounds than 220.
    # (not necessarily prime; only gcd and size matter to the check)
    big = next(n for n in range(2 ** 300, 2 ** 300 + 10) if (n - 1) % 5)
    with pytest.raises(ValueError, match="rounds"):
        mimc.check_parameters(Curve("big", big, "big"))


def test_legacy_outputs_unchanged():
    assert crypto.mimc_sponge(1, 2) == LEGACY_GOLDEN["mimc_sponge(1, 2)"]
    assert crypto.mimc_sponge(0, 0) == LEGACY_GOLDEN["mimc_sponge(0, 0)"]
    assert crypto.hash_left_right(1, 2) == LEGACY_GOLDEN["hash_left_right(1, 2)"]
    z = crypto.ZERO_VALUE
    assert crypto.hash_left_right(z, z) == LEGACY_GOLDEN["hash_left_right(Z, Z)"]
    assert crypto._mimc_feistel(5, 7, 3) == LEGACY_GOLDEN["_mimc_feistel(5, 7, 3)"]
    assert MerkleTree(20, [1, 2, 3, 4, 5], curve="bn254").root() == LEGACY_GOLDEN["MerkleTree(20, [1..5]).root()"]


def test_generic_bn254_k0_matches_legacy():
    rng = random.Random(1)
    p = crypto.FIELD_PRIME
    for _ in range(10):
        a, b = rng.randrange(p), rng.randrange(p)
        assert mimc.mimc_feistel(a, b, 0, "bn254") == crypto.mimc_sponge(a, b)
        assert mimc.hash_left_right(a, b, "bn254") == crypto.hash_left_right(a, b)
    assert mimc.zero_value("bn254") == crypto.ZERO_VALUE


def test_zeros_match_legacy_contract_table():
    assert mimc.zeros(31, "bn254") == _legacy_zeros_table()


def test_merkle_tree_curve_param():
    leaves = [3, 1, 4, 1, 5, 9, 2, 6]
    assert MerkleTree(20, leaves).curve == DEFAULT_CURVE == "bls12-381"
    legacy = MerkleTree(20, leaves, curve="bn254")
    bls = MerkleTree(20, leaves, curve="bls12-381")
    assert bls.root() != legacy.root()
    assert bls.zeros == mimc.zeros(20, "bls12-381")
    # path recomputes the root
    elems, idx = bls.path(5)
    node = leaves[5]
    for e, i in zip(elems, idx):
        node = mimc.hash_left_right(e, node, "bls12-381") if i else mimc.hash_left_right(node, e, "bls12-381")
    assert node == bls.root()


def test_out_of_field_rejected():
    r = BLS12_381.scalar_field
    with pytest.raises(ValueError):
        mimc.hash_left_right(r, 0, "bls12-381")
    # r_bn254 < r_bls12_381, so BN254's modulus is a valid BLS12-381 element
    mimc.hash_left_right(BN254.scalar_field, 0, "bls12-381")


def test_generated_bn254_bytecode_is_legacy_bytecode():
    legacy = json.loads((REPO / "contracts" / "legacy" / "MiMCSponge_bytecode.json").read_text())["runtimeBytecode"]
    assert "0x" + gen.hasher_bytecode(BN254).hex() == legacy.lower()


def test_generated_artifacts_up_to_date():
    assert gen.main(["--check"]) == 0


def test_circom_sources_parallel_across_curves():
    """The BLS12-381 circom files differ from the (proven) BN254 ones only in field data."""
    v2dir = REPO / "circuits"
    bn = (v2dir / "withdraw_bn254.circom").read_text()
    bls = (v2dir / "withdraw_bls12_381.circom").read_text()
    assert bn.replace("bn254", "X").replace("bn128", "P") == bls.replace("bls12_381", "X").replace(
        "bls12-381", "X"
    ).replace("bls12381", "P")

    def skeleton(path):
        text = path.read_text()
        return re.sub(r"\d{2,}", "N", text.split("\n", 4)[4])  # drop comment header, mask numbers

    assert skeleton(v2dir / "mimcsponge_constants_bn254.circom") == skeleton(
        v2dir / "mimcsponge_constants_bls12_381.circom"
    )
    for cid in CURVES:
        src = (v2dir / f"mimcsponge_constants_{get_curve(cid).slug}.circom").read_text()
        nums = [int(x) for x in re.findall(r"^\s+(\d+),?$", src, re.M)]
        assert nums == list(mimc.round_constants(cid))

    # The shared sources use no circomlib (BN254-specific) gadgets.
    for name in ("withdraw.circom", "merkleTree.circom", "mimcsponge.circom"):
        text = re.sub(r"//.*", "", (v2dir / name).read_text())
        assert "circomlib" not in text and "Pedersen" not in text and "Num2Bits" not in text
