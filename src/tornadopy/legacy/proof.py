"""LEGACY withdrawal proof generation and verification (BN254, original Tornado keys).

Only for the original Tornado Cash pools; see :mod:`tornadopy.proof` for the v2 path.
Everything runs in-process via groth16py.

Three pieces the withdrawal path needs, all pure Python + Rust:

* ``generate_merkle_proof`` — read the contract's Deposit events (via boa), rebuild
  the MiMC Merkle tree, locate our leaf and return (root, pathElements, pathIndices).
* ``generate_proof`` — produce the proof bytes the on-chain Verifier decodes as
  ``uint256[8]`` plus the public args.
* ``_verify_proof_locally`` — check the proof off-chain before we ever submit it.

Both prove and verify run through ``groth16py`` (arkworks-backed, pure Rust):

* **Prove** — ``import_websnark_pk`` loads the *deployed* proving key so the proof
  verifies against the **existing on-chain Verifier, no redeploy**, and ``prove_legacy``
  computes the circom-1 witness in-process.
* **Verify** — ``Verifier.verify`` against this repo's legacy verifying key.
"""
import os
from pathlib import Path

import groth16py

from ..curves import LEGACY_CURVE
from ..merkle import MerkleTree
from ..paths import LEGACY_BUILD
from ..utils import to_hex

_CIRCUIT_JSON = Path(os.getenv("TORNADO_LEGACY_CIRCUIT", LEGACY_BUILD / "withdraw.json"))
_PROVING_KEY_BIN = Path(os.getenv("TORNADO_LEGACY_PROVING_KEY", LEGACY_BUILD / "withdraw_proving_key.bin"))
_VK_JSON = Path(os.getenv("TORNADO_LEGACY_VK", LEGACY_BUILD / "withdraw_verification_key.json"))

MERKLE_TREE_HEIGHT = int(os.getenv("MERKLE_TREE_HEIGHT", "20"))


def _leaves_from_contract(tornado):
    """Ordered commitment list from a boa contract's Deposit events.

    NB: boa's in-process ``get_logs`` only exposes the *last* computation's logs, so this
    fallback is meant for the single-deposit demo/test path. For a live instance with many
    deposits, pass ``leaves`` explicitly (see :func:`fetch_deposit_leaves`).
    """
    events = [log for log in tornado.get_logs(strict=False) if type(log).__name__ == "Deposit"]
    events.sort(key=lambda e: e.leafIndex)
    return [int.from_bytes(e.commitment, "big") for e in events]


def fetch_deposit_leaves(rpc, address, from_block=0, chunk=None):
    """Read every Deposit commitment for a live instance via ``eth_getLogs`` (read-only).

    Returns the commitments in leaf-index order — the leaves to rebuild the tree. ``chunk``
    scans in fixed block windows for RPCs that cap ``eth_getLogs`` ranges.
    """
    from web3 import Web3

    w3 = Web3(Web3.HTTPProvider(rpc))
    abi = [{
        "anonymous": False, "name": "Deposit", "type": "event",
        "inputs": [
            {"indexed": True, "name": "commitment", "type": "bytes32"},
            {"indexed": False, "name": "leafIndex", "type": "uint32"},
            {"indexed": False, "name": "timestamp", "type": "uint256"},
        ],
    }]
    event = w3.eth.contract(address=Web3.to_checksum_address(address), abi=abi).events.Deposit
    if not chunk:
        logs = list(event.get_logs(from_block=from_block))
    else:
        latest, logs, start = w3.eth.block_number, [], from_block
        while start <= latest:
            end = min(start + chunk - 1, latest)
            logs += event.get_logs(from_block=start, to_block=end)
            start = end + 1
    logs.sort(key=lambda e: e["args"]["leafIndex"])
    return [int.from_bytes(e["args"]["commitment"], "big") for e in logs]


def generate_merkle_proof(tornado, deposit, leaves=None, height=MERKLE_TREE_HEIGHT, quiet=False):
    """Rebuild the deposit tree and return the proof (root, pathElements, pathIndices).

    `leaves` is the ordered list of deposit commitments; if omitted it is read from the
    contract's events (single-deposit fallback — see :func:`_leaves_from_contract`).
    """
    if not quiet:
        print("Getting current state from tornado contract")

    if leaves is None:
        leaves = _leaves_from_contract(tornado)
    tree = MerkleTree(height, leaves, curve=LEGACY_CURVE)

    try:
        leaf_index = leaves.index(deposit["commitment"])
    except ValueError:
        leaf_index = -1

    root = tree.root()
    root_bytes = root.to_bytes(32, "big")
    nullifier_bytes = deposit["nullifierHash"].to_bytes(32, "big")
    if not tornado.isKnownRoot(root_bytes):
        raise AssertionError("Merkle tree is corrupted")
    if tornado.isSpent(nullifier_bytes):
        raise AssertionError("The note is already spent")
    if leaf_index < 0:
        raise AssertionError("The deposit is not found in the tree")

    path_elements, path_indices = tree.path(leaf_index)
    return {"root": root, "pathElements": path_elements, "pathIndices": path_indices}


def generate_proof(tornado, deposit, recipient, relayer=0, fee=0, refund=0,
                   leaves=None, height=MERKLE_TREE_HEIGHT, quiet=False):
    """Generate the SNARK proof + public args for a withdrawal."""
    merkle = generate_merkle_proof(tornado, deposit, leaves=leaves, height=height, quiet=quiet)

    recipient_int = int(recipient, 16) if isinstance(recipient, str) else int(recipient)
    relayer_int = int(relayer, 16) if isinstance(relayer, str) else int(relayer)

    inputs = {
        "root": merkle["root"],
        "nullifierHash": deposit["nullifierHash"],
        "recipient": recipient_int,
        "relayer": relayer_int,
        "fee": int(fee),
        "refund": int(refund),
        "nullifier": deposit["nullifier"],
        "secret": deposit["secret"],
        "pathElements": [int(x) for x in merkle["pathElements"]],
        "pathIndices": [int(x) for x in merkle["pathIndices"]],
    }

    proof = _run_prover(inputs, quiet=quiet)

    # Public inputs in the circuit's signal order: root, nullifierHash, recipient,
    # relayer, fee, refund (matches Verifier.verifyProof's uint256[6]).
    public_inputs = [
        merkle["root"],
        deposit["nullifierHash"],
        recipient_int,
        relayer_int,
        int(fee),
        int(refund),
    ]
    _verify_proof_locally(proof, public_inputs, quiet=quiet)

    args = [
        to_hex(merkle["root"]),
        to_hex(deposit["nullifierHash"]),
        to_hex(recipient_int, 20),
        to_hex(relayer_int, 20),
        to_hex(int(fee)),
        to_hex(int(refund)),
    ]
    return {"proof": proof, "args": args}


def _verify_proof_locally(proof_hex, public_inputs, quiet=False):
    """Verify the freshly generated proof off-chain with groth16py before submitting.

    groth16py verifies against the legacy Tornado verifying key (pure Rust). This catches
    a bad proof locally instead of paying gas for an on-chain revert.
    """
    if not _VK_JSON.exists():
        if not quiet:
            print(f"Skipping local proof check (verifying key not found at {_VK_JSON})")
        return
    vk = groth16py.VerifyingKey.from_snarkjs_file(str(_VK_JSON))
    ok = groth16py.Verifier(vk).verify(bytes.fromhex(proof_hex[2:]), public_inputs)
    if not ok:
        raise RuntimeError(
            "Generated proof failed local groth16py verification; refusing to submit it"
        )
    if not quiet:
        print("Proof verified locally (groth16py)")


def _run_prover(inputs, quiet=False):
    """Generate the withdrawal proof with groth16py — pure Rust.

    Imports the *deployed* proving key (`withdraw_proving_key.bin`) so the proof
    verifies against the existing on-chain Verifier without a redeploy, and generates
    the circom-1 witness in-process via ``prove_legacy``. Returns the proof as a
    ``0x``-prefixed hex string (the ``uint256[8]`` blob the Verifier decodes).
    """
    for artifact in (_PROVING_KEY_BIN, _VK_JSON, _CIRCUIT_JSON):
        if not artifact.exists():
            raise FileNotFoundError(
                f"Missing proving artifact: {artifact}. Run `tornado-cli legacy download` first."
            )

    if not quiet:
        print("Generating SNARK proof (groth16py)")

    pk, _vk = groth16py.import_websnark_pk(
        str(_PROVING_KEY_BIN), str(_VK_JSON), str(_CIRCUIT_JSON)
    )
    proof = groth16py.prove_legacy(pk, str(_CIRCUIT_JSON), inputs)
    return "0x" + proof.hex()
