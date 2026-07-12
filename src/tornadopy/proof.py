"""Withdrawal proof generation and verification.

Three pieces the withdrawal path needs:

* ``generate_merkle_proof`` — pure Python: fetch Deposit events, rebuild the
  MiMC Merkle tree, locate our leaf and return (root, pathElements, pathIndices).
* ``generate_proof`` — produces the proof bytes the on-chain Verifier decodes as
  ``abi.decode(proof, (uint256[8]))`` plus the public args.
* ``_verify_proof_locally`` — checks the proof off-chain with ``groth16py`` before
  we ever submit it, against this repo's legacy verifying key.

Split of labour, current state:

* **Verify** → ``groth16py`` (pure-Rust, no Node). It verifies against the legacy
  Tornado VK today, so we use it as a pre-submission sanity check.
* **Prove** → still ``scripts/prove.js`` (websnark + Node). groth16py cannot yet
  generate proofs for the *existing deployed* verifier (that needs legacy
  proving-key import + a circom-1 witness pathway — see
  ``docs/groth16py-integration-requirements.md``). Once that ships, ``_run_prover``
  is the single seam to swap over to ``groth16py``.
"""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import groth16py

from .merkle import MerkleTree
from .utils import to_hex

_ROOT = Path(__file__).resolve().parents[2]
_PROVER_JS = _ROOT / "scripts" / "prove.js"
_VK_JSON = Path(os.getenv("TORNADO_VK", _ROOT / "build/circuits/withdraw_verification_key.json"))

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


def _run_prover(circuit_input, quiet=False):
    """Shell out to the websnark Node prover and return the Solidity proof bytes.

    The prover (``scripts/prove.js``) emits the proof already packed as the
    Verifier's ``abi.decode(proof, (uint256[8]))`` via websnark ``toSolidityInput``.

    NOTE: this is the last JavaScript dependency in the withdrawal path. Replace the
    body with ``groth16py`` proving once it can import the legacy proving key and run
    a circom-1 witness (see ``docs/groth16py-integration-requirements.md``); callers
    and the returned format stay the same.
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
