"""Withdrawal proof generation and verification — fully in-process via groth16py.

Three pieces the withdrawal path needs, all pure Python/Rust (no Node.js):

* ``generate_merkle_proof`` — fetch Deposit events, rebuild the MiMC Merkle tree,
  locate our leaf and return (root, pathElements, pathIndices).
* ``generate_proof`` — produce the proof bytes the on-chain Verifier decodes as
  ``abi.decode(proof, (uint256[8]))`` plus the public args.
* ``_verify_proof_locally`` — check the proof off-chain before we ever submit it.

Both prove and verify run through ``groth16py`` (arkworks-backed):

* **Prove** — ``import_websnark_pk`` loads the *deployed* websnark proving key so the
  proof verifies against the **existing on-chain Verifier, no redeploy**, and
  ``prove_legacy`` computes the circom-1 witness in-process (pure Rust, no Node).
* **Verify** — ``Verifier.verify`` against this repo's legacy verifying key.
"""
import os
from pathlib import Path

import groth16py

from .merkle import MerkleTree
from .utils import to_hex

_ROOT = Path(__file__).resolve().parents[2]
_CIRCUIT_JSON = Path(os.getenv("TORNADO_CIRCUIT", _ROOT / "build/circuits/withdraw.json"))
_PROVING_KEY_BIN = Path(os.getenv("TORNADO_PROVING_KEY", _ROOT / "build/circuits/withdraw_proving_key.bin"))
_VK_JSON = Path(os.getenv("TORNADO_VK", _ROOT / "build/circuits/withdraw_verification_key.json"))

MERKLE_TREE_HEIGHT = int(os.getenv("MERKLE_TREE_HEIGHT", "20"))

# Some RPCs cap eth_getLogs block ranges (e.g. public nodes, or a mainnet fork). Set
# TORNADO_LOG_CHUNK to a window size to scan in chunks, and TORNADO_FROM_BLOCK to skip
# history before the instance's deployment. 0 (default) = a single from_block=0 call.
_LOG_CHUNK = int(os.getenv("TORNADO_LOG_CHUNK", "0"))
_FROM_BLOCK = int(os.getenv("TORNADO_FROM_BLOCK", "0"))


def _fetch_deposit_logs(tornado, from_block, chunk):
    """Fetch all Deposit logs, optionally in fixed block-range chunks (range-limited RPCs)."""
    deposit_event = tornado.events.Deposit
    if not chunk:
        return list(deposit_event.get_logs(from_block=from_block))
    latest = tornado.w3.eth.block_number
    logs, start = [], from_block
    while start <= latest:
        end = min(start + chunk - 1, latest)
        logs += deposit_event.get_logs(from_block=start, to_block=end)
        start = end + 1
    return logs


def generate_merkle_proof(tornado, deposit, height=MERKLE_TREE_HEIGHT, quiet=False,
                          from_block=None, chunk=None):
    """Rebuild the deposit tree from events and return the proof for `deposit`.

    `from_block`/`chunk` default to the TORNADO_FROM_BLOCK/TORNADO_LOG_CHUNK env vars
    (0 / single-call). Set them for RPCs that cap eth_getLogs ranges.
    """
    if not quiet:
        print("Getting current state from tornado contract")

    from_block = _FROM_BLOCK if from_block is None else from_block
    chunk = _LOG_CHUNK if chunk is None else chunk
    events = _fetch_deposit_logs(tornado, from_block, chunk)
    events = sorted(events, key=lambda e: e["args"]["leafIndex"])
    leaves = [int.from_bytes(e["args"]["commitment"], "big") for e in events]
    tree = MerkleTree(height, leaves)

    leaf_index = next(
        (e["args"]["leafIndex"] for e in events
         if int.from_bytes(e["args"]["commitment"], "big") == deposit["commitment"]),
        -1,
    )

    root = tree.root()
    root_bytes = root.to_bytes(32, "big")
    nullifier_bytes = deposit["nullifierHash"].to_bytes(32, "big")
    if not tornado.functions.isKnownRoot(root_bytes).call():
        raise AssertionError("Merkle tree is corrupted")
    if tornado.functions.isSpent(nullifier_bytes).call():
        raise AssertionError("The note is already spent")
    if leaf_index < 0:
        raise AssertionError("The deposit is not found in the tree")

    path_elements, path_indices = tree.path(leaf_index)
    return {"root": root, "pathElements": path_elements, "pathIndices": path_indices}


def generate_proof(tornado, deposit, recipient, relayer=0, fee=0, refund=0,
                   height=MERKLE_TREE_HEIGHT, quiet=False, from_block=None, chunk=None):
    """Generate the SNARK proof + public args for a withdrawal."""
    merkle = generate_merkle_proof(tornado, deposit, height=height, quiet=quiet,
                                   from_block=from_block, chunk=chunk)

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

    groth16py verifies against the legacy Tornado verifying key (pure Rust, no Node).
    This catches a bad proof locally instead of paying gas for an on-chain revert —
    e.g. the invalid proofs the legacy snarkjs CLI produced on modern Node.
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
    """Generate the withdrawal proof with groth16py — pure Rust, no Node.

    Imports the *deployed* websnark proving key (`withdraw_proving_key.bin`) so the
    proof verifies against the existing on-chain Verifier without a redeploy, and
    generates the circom-1 witness in-process via ``prove_legacy``. Returns the proof
    as a ``0x``-prefixed hex string (the ``abi.decode(proof, (uint256[8]))`` blob).
    """
    for artifact in (_PROVING_KEY_BIN, _VK_JSON, _CIRCUIT_JSON):
        if not artifact.exists():
            raise FileNotFoundError(
                f"Missing proving artifact: {artifact}. Run `npm run build:circuit` "
                f"or `tornado-cli download` first."
            )

    if not quiet:
        print("Generating SNARK proof (groth16py)")

    pk, _vk = groth16py.import_websnark_pk(
        str(_PROVING_KEY_BIN), str(_VK_JSON), str(_CIRCUIT_JSON)
    )
    proof = groth16py.prove_legacy(pk, str(_CIRCUIT_JSON), inputs)
    return "0x" + proof.hex()
