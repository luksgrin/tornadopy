"""Withdrawal proof generation.

Two pieces the withdrawal path needs:

* ``generate_merkle_proof`` — pure Python: fetch Deposit events, rebuild the
  MiMC Merkle tree, locate our leaf and return (root, pathElements, pathIndices).
* ``generate_proof`` — shells out to ``scripts/prove.js`` (a small websnark-based
  Node prover) with the circuit input, and returns the proof bytes the on-chain
  Verifier decodes as ``abi.decode(proof, (uint256[8]))`` plus the public args.

Proving is delegated to Node because it needs the circom/websnark toolchain and
the Tornado-era artifacts (``npm run build:circuit`` / ``tornado-cli download``).
"""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .merkle import MerkleTree
from .utils import to_hex

_ROOT = Path(__file__).resolve().parents[2]
_PROVER_JS = _ROOT / "scripts" / "prove.js"

MERKLE_TREE_HEIGHT = int(os.getenv("MERKLE_TREE_HEIGHT", "20"))


def generate_merkle_proof(tornado, deposit, height=MERKLE_TREE_HEIGHT, quiet=False):
    """Rebuild the deposit tree from events and return the proof for `deposit`."""
    if not quiet:
        print("Getting current state from tornado contract")

    events = tornado.events.Deposit.get_logs(from_block=0)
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
                   height=MERKLE_TREE_HEIGHT, quiet=False):
    """Generate the SNARK proof + public args for a withdrawal."""
    merkle = generate_merkle_proof(tornado, deposit, height=height, quiet=quiet)

    recipient_int = int(recipient, 16) if isinstance(recipient, str) else int(recipient)
    relayer_int = int(relayer, 16) if isinstance(relayer, str) else int(relayer)

    circuit_input = {
        "root": str(merkle["root"]),
        "nullifierHash": str(deposit["nullifierHash"]),
        "recipient": str(recipient_int),
        "relayer": str(relayer_int),
        "fee": str(int(fee)),
        "refund": str(int(refund)),
        "nullifier": str(deposit["nullifier"]),
        "secret": str(deposit["secret"]),
        "pathElements": [str(x) for x in merkle["pathElements"]],
        "pathIndices": merkle["pathIndices"],
    }

    proof = _run_prover(circuit_input, quiet=quiet)

    args = [
        to_hex(merkle["root"]),
        to_hex(deposit["nullifierHash"]),
        to_hex(recipient_int, 20),
        to_hex(relayer_int, 20),
        to_hex(int(fee)),
        to_hex(int(refund)),
    ]
    return {"proof": proof, "args": args}


def _run_prover(circuit_input, quiet=False):
    """Shell out to the websnark Node prover and return the Solidity proof bytes.

    The prover (``scripts/prove.js``) emits the proof already packed as the
    Verifier's ``abi.decode(proof, (uint256[8]))`` via websnark ``toSolidityInput``.
    """
    node = shutil.which(os.getenv("TORNADO_NODE", "node"))
    if node is None:
        raise RuntimeError("`node` not found on PATH; it is required to generate withdrawal proofs.")
    if not _PROVER_JS.exists():
        raise FileNotFoundError(f"Prover script not found: {_PROVER_JS}")

    if not quiet:
        print("Generating SNARK proof")

    with tempfile.TemporaryDirectory() as tmp:
        input_path = Path(tmp) / "input.json"
        input_path.write_text(json.dumps(circuit_input))
        result = subprocess.run(
            [node, str(_PROVER_JS), str(input_path)], capture_output=True, text=True
        )
    if result.returncode != 0:
        raise RuntimeError(f"proof generation failed:\n{result.stdout}\n{result.stderr}")

    proof = result.stdout.strip()
    if not proof.startswith("0x"):
        raise RuntimeError(f"unexpected prover output: {proof[:200]}")
    return proof
