"""tornadopy v2 note scheme: MiMCSponge-only, curve-parameterised.

v1 (Tornado) hashes notes with a Pedersen hash on Baby Jubjub, an elliptic curve
embedded in BN254's scalar field. v2 drops it: every hash is MiMCSponge over
the scalar field Fr of the selected pairing curve, domain-separated by the MiMC
key ``k``:

====================  ==========================================  ===
use                   definition                                  k
====================  ==========================================  ===
Merkle tree node      MiMCSponge(left, right)                     0
note commitment       MiMCSponge(nullifier, secret)               1
nullifier hash        MiMCSponge(nullifier)                       2
====================  ==========================================  ===

(each with a single output). ``nullifier`` and ``secret`` are random 31-byte
integers, so they are below r for every registered curve. The circuits in
``circuits/v2`` and the contracts in ``contracts/v2`` implement the same scheme.
"""
import os
from pathlib import Path

from . import mimc
from .curves import DEFAULT_CURVE, get_curve

DOMAIN_MERKLE = 0
DOMAIN_COMMITMENT = 1
DOMAIN_NULLIFIER = 2

#: Default Merkle tree height of the v2 withdraw circuit.
TREE_HEIGHT = 20

_REPO = Path(__file__).resolve().parents[2]


def hash_left_right(left: int, right: int, curve=DEFAULT_CURVE) -> int:
    """Merkle node hash (k = 0)."""
    return mimc.hash_left_right(left, right, curve)


def commitment_hash(nullifier: int, secret: int, curve=DEFAULT_CURVE) -> int:
    """Note commitment: MiMCSponge(nullifier, secret), k = 1."""
    return mimc.mimc_sponge((nullifier, secret), k=DOMAIN_COMMITMENT, curve=curve)[0]


def nullifier_hash(nullifier: int, curve=DEFAULT_CURVE) -> int:
    """Nullifier hash: MiMCSponge(nullifier), k = 2."""
    return mimc.mimc_sponge((nullifier,), k=DOMAIN_NULLIFIER, curve=curve)[0]


def zero_value(curve=DEFAULT_CURVE) -> int:
    """Merkle zero leaf, ``keccak256("tornado") mod r``."""
    return mimc.zero_value(curve)


def _rbytes_int(nbytes=31):
    """Random little-endian integer of ``nbytes`` bytes (circomlib rbigint)."""
    return int.from_bytes(os.urandom(nbytes), "little")


def create_deposit(nullifier=None, secret=None, curve=DEFAULT_CURVE) -> dict:
    """Build a v2 deposit for ``curve`` from a nullifier/secret (random if omitted).

    Same keys as :func:`tornadopy.crypto.create_deposit` plus ``curve``; the
    ``preimage`` (31-byte LE nullifier || 31-byte LE secret) is kept so the note
    string format can stay the same.
    """
    c = get_curve(curve)
    if nullifier is None:
        nullifier = _rbytes_int(31)
    if secret is None:
        secret = _rbytes_int(31)
    for name, v in (("nullifier", nullifier), ("secret", secret)):
        if not 0 <= v < 2 ** 248:
            raise ValueError(f"{name} must be a 31-byte integer")

    commitment = commitment_hash(nullifier, secret, c)
    nhash = nullifier_hash(nullifier, c)
    return {
        "curve": c.id,
        "nullifier": nullifier,
        "secret": secret,
        "preimage": nullifier.to_bytes(31, "little") + secret.to_bytes(31, "little"),
        "commitment": commitment,
        "commitmentHex": "0x" + format(commitment, "064x"),
        "nullifierHash": nhash,
        "nullifierHex": "0x" + format(nhash, "064x"),
    }


def withdraw_inputs(deposit: dict, tree, leaf_index: int, recipient: int,
                    relayer: int = 0, fee: int = 0, refund: int = 0) -> dict:
    """Input signals of the v2 withdraw circuit for ``deposit`` at ``leaf_index``.

    ``tree`` is a :class:`tornadopy.merkle.MerkleTree` over the deposit's curve.
    Public inputs, in order: root, nullifierHash, recipient, relayer, fee, refund.
    """
    if getattr(tree, "curve", deposit["curve"]) != deposit["curve"]:
        raise ValueError("tree and deposit are over different curves")
    path_elements, path_indices = tree.path(leaf_index)
    return {
        "root": tree.root(),
        "nullifierHash": deposit["nullifierHash"],
        "recipient": int(recipient),
        "relayer": int(relayer),
        "fee": int(fee),
        "refund": int(refund),
        "nullifier": deposit["nullifier"],
        "secret": deposit["secret"],
        "pathElements": path_elements,
        "pathIndices": path_indices,
    }


PUBLIC_INPUTS = ("root", "nullifierHash", "recipient", "relayer", "fee", "refund")


def public_inputs(inputs: dict) -> list[int]:
    """The public-input vector, in circuit order, from :func:`withdraw_inputs`' output."""
    return [int(inputs[k]) for k in PUBLIC_INPUTS]


def withdraw_circuit_path(curve=DEFAULT_CURVE) -> Path:
    """Path of the v2 withdraw circuit entry point for ``curve``."""
    return _REPO / "circuits" / "v2" / f"withdraw_{get_curve(curve).slug}.circom"


def hasher_bytecode_path(curve=DEFAULT_CURVE) -> Path:
    """Path of the v2 on-chain MiMCSponge hasher runtime bytecode JSON for ``curve``."""
    return _REPO / "contracts" / "v2" / f"MiMCSponge_{get_curve(curve).slug}_bytecode.json"
