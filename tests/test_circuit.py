"""Circuit <-> Python agreement for the v2 withdraw circuit, on every registered curve."""
import groth16py
import pytest

from tornadopy import proof as tproof
from tornadopy import trusted_setup, v2
from tornadopy.curves import get_curve
from tornadopy.merkle import MerkleTree

PROOF_BYTES = {"bn254": 256, "bls12-381": 512}


@pytest.fixture(scope="session")
def withdrawal(curve):
    deposit = v2.create_deposit(curve=curve)
    others = [v2.create_deposit(curve=curve)["commitment"] for _ in range(4)]
    leaves = others[:3] + [deposit["commitment"]] + others[3:]
    tree = MerkleTree(v2.TREE_HEIGHT, leaves, curve=curve)
    inputs = v2.withdraw_inputs(
        deposit, tree, 3, recipient=0x1111111111111111111111111111111111111111,
        relayer=0x2222222222222222222222222222222222222222, fee=10**15, refund=0,
    )
    return deposit, tree, inputs


@pytest.fixture(scope="session")
def good_proof(keys, withdrawal):
    pk, _ = keys
    return groth16py.prove(pk, withdrawal[2])


def _assert_rejected(keys, inputs):
    """An unsatisfiable witness must not yield a proof that verifies for its public inputs.
    groth16py 0.3 checks the constraints while computing the witness and raises
    WitnessError; tornadopy surfaces it as ProofError."""
    pk, vk = keys
    with pytest.raises(groth16py.WitnessError):
        groth16py.prove(pk, inputs)
    with pytest.raises(tproof.ProofError, match="do not satisfy"):
        tproof.prove(inputs, vk.curve, keys=keys, quiet=True)


def test_setup_artifacts(curve, keys, build_dir):
    pk, vk = keys
    assert pk.curve == vk.curve == get_curve(curve).id
    assert vk.n_public == 6
    paths = trusted_setup.artifact_paths(curve)
    assert paths["pk"].parent == build_dir / get_curve(curve).slug
    assert trusted_setup.is_set_up(curve)
    verifier = paths["verifier"].read_text()
    assert verifier.startswith("# pragma version")
    assert "SINGLE-PARTY trusted setup" in verifier
    assert f"def verifyProof(proof: Bytes[{PROOF_BYTES[curve]}], input: uint256[N_PUBLIC]) -> bool:" in verifier


def test_prove_and_verify(curve, keys, withdrawal, good_proof):
    _, vk = keys
    assert len(good_proof) == PROOF_BYTES[curve]
    assert groth16py.Verifier(vk).verify(good_proof, v2.public_inputs(withdrawal[2]))


def test_tampered_public_inputs_rejected(keys, withdrawal, good_proof):
    verifier = groth16py.Verifier(keys[1])
    good = v2.public_inputs(withdrawal[2])
    for idx in range(6):  # root, nullifierHash, recipient, relayer, fee, refund
        bad = list(good)
        bad[idx] += 1
        assert not verifier.verify(good_proof, bad), f"public input {v2.PUBLIC_INPUTS[idx]} not bound"


def test_wrong_secret_rejected(keys, withdrawal):
    inputs = withdrawal[2]
    _assert_rejected(keys, {**inputs, "secret": inputs["secret"] ^ 1})


def test_wrong_root_rejected(curve, keys, withdrawal):
    _, tree, inputs = withdrawal
    stale = MerkleTree(v2.TREE_HEIGHT, tree.layers[0][:3], curve=curve).root()
    _assert_rejected(keys, {**inputs, "root": stale})


def test_wrong_path_rejected(keys, withdrawal):
    inputs = withdrawal[2]
    path = list(inputs["pathElements"])
    path[5] += 1
    _assert_rejected(keys, {**inputs, "pathElements": path})


def test_wrong_domain_nullifier_hash_rejected(curve, keys, withdrawal):
    deposit, _, inputs = withdrawal
    # the nullifier hashed in the Merkle (k = 0) domain instead of k = 2
    _assert_rejected(keys, {**inputs, "nullifierHash": v2.hash_left_right(deposit["nullifier"], 0, curve)})


def test_other_curve_note_rejected(curve, keys, withdrawal):
    """The same nullifier/secret hashed over the other curve does not satisfy this circuit."""
    _, _, inputs = withdrawal
    other = "bn254" if curve == "bls12-381" else "bls12-381"
    d = v2.create_deposit(inputs["nullifier"], inputs["secret"], curve=other)
    _assert_rejected(keys, {**inputs, "nullifierHash": d["nullifierHash"] % get_curve(curve).scalar_field})
