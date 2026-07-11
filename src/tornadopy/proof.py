"""Withdrawal proof generation.

Two pieces the withdrawal path needs:

* ``generate_merkle_proof`` — pure Python: fetch Deposit events, rebuild the
  MiMC Merkle tree, locate our leaf and return (root, pathElements, pathIndices).
* ``generate_proof`` — shells out to ``snarkjs`` (Groth16) with the circuit and
  proving key produced by ``npm run build:circuit`` / ``tornado-cli download``,
  then packs the proof into the ``bytes`` blob the on-chain Verifier decodes as
  ``abi.decode(proof, (uint256[8]))``.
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
_CIRCUIT = Path(os.getenv("TORNADO_CIRCUIT", _ROOT / "build/circuits/withdraw.json"))
_PROVING_KEY = Path(os.getenv("TORNADO_PROVING_KEY", _ROOT / "build/circuits/withdraw_proving_key.json"))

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


def _pack_proof(proof_json):
    """Pack a snarkjs Groth16 proof into abi.encode(uint256[8]) for the Verifier.

    Note the swap of each G2 Fp2 component pair — the convention the Solidity
    verifier expects (matches ``snarkjs zkey export soliditycalldata``).
    """
    a = proof_json["pi_a"]
    b = proof_json["pi_b"]
    c = proof_json["pi_c"]
    elements = [
        int(a[0]), int(a[1]),
        int(b[0][1]), int(b[0][0]),
        int(b[1][1]), int(b[1][0]),
        int(c[0]), int(c[1]),
    ]
    return b"".join(x.to_bytes(32, "big") for x in elements)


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

    proof_json = _run_snarkjs(circuit_input, quiet=quiet)
    proof = "0x" + _pack_proof(proof_json).hex()

    args = [
        to_hex(merkle["root"]),
        to_hex(deposit["nullifierHash"]),
        to_hex(recipient_int, 20),
        to_hex(relayer_int, 20),
        to_hex(int(fee)),
        to_hex(int(refund)),
    ]
    return {"proof": proof, "args": args}


def _run_snarkjs(circuit_input, quiet=False):
    """Run snarkjs (calculate witness + prove) and return the parsed proof JSON.

    Requires the ``snarkjs`` CLI on PATH and the circuit/proving-key artifacts
    (produced by ``npm run build:circuit`` or ``tornado-cli download``).
    """
    snarkjs = shutil.which("snarkjs")
    if snarkjs is None:
        raise RuntimeError(
            "snarkjs CLI not found on PATH. Install it (`npm i -g snarkjs`) to "
            "generate withdrawal proofs."
        )
    for artifact in (_CIRCUIT, _PROVING_KEY):
        if not artifact.exists():
            raise FileNotFoundError(
                f"Missing proving artifact: {artifact}. Run `npm run build:circuit` "
                f"or `tornado-cli download` first."
            )

    if not quiet:
        print("Generating SNARK proof")

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        input_path = tmp / "input.json"
        witness_path = tmp / "witness.json"
        proof_path = tmp / "proof.json"
        public_path = tmp / "public.json"
        input_path.write_text(json.dumps(circuit_input))

        _snarkjs(snarkjs, ["calculatewitness",
                           "--circuit", str(_CIRCUIT),
                           "--input", str(input_path),
                           "--witness", str(witness_path)])
        _snarkjs(snarkjs, ["proof",
                           "--witness", str(witness_path),
                           "--provingkey", str(_PROVING_KEY),
                           "--proof", str(proof_path),
                           "--public", str(public_path)])
        return json.loads(proof_path.read_text())


def _snarkjs(binary, args):
    result = subprocess.run([binary, *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"snarkjs {args[0]} failed:\n{result.stdout}\n{result.stderr}"
        )
    return result
