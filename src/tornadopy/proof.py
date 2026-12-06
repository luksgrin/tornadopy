"""v2 withdrawal proofs: rebuild the tree, prove with groth16py, verify locally.

* :func:`generate_merkle_proof` rebuilds the deposit tree over the note's curve from the
  instance's ``Deposit`` commitments and checks it against the contract (known root,
  unspent nullifier, matching field);
* :func:`generate_proof` proves the withdrawal with the curve's proving key (from
  ``tornado-setup``; run automatically if missing) and verifies the proof off-chain
  before anything is submitted;
* :func:`withdraw_args` turns the result into the positional arguments of
  ``Tornado.withdraw``.

Proofs are 512 bytes on BLS12-381 (``A || B || C``, EIP-2537 encoding) and 256 bytes on
BN254; the contract takes either as ``Bytes[512]``.
"""
import groth16py
from eth_utils import to_checksum_address

from . import trusted_setup, v2
from .curves import get_curve
from .merkle import MerkleTree
from .utils import to_hex

MERKLE_TREE_HEIGHT = v2.TREE_HEIGHT


class ProofError(RuntimeError):
    """A withdrawal proof could not be produced (bad note/tree state or unsatisfied circuit)."""


def leaves_from_contract(tornado):
    """Ordered commitment list from a boa contract's Deposit events.

    NB: boa's in-process ``get_logs`` only exposes the *last* computation's logs, so this
    fallback is meant for the single-deposit demo/test path. For a live instance with many
    deposits, pass ``leaves`` explicitly (see :func:`fetch_deposit_leaves`).
    """
    events = [log for log in tornado.get_logs(strict=False) if type(log).__name__ == "Deposit"]
    events.sort(key=lambda e: e.leafIndex)
    return [int.from_bytes(e.commitment, "big") for e in events]


def fetch_deposit_leaves(rpc, address, from_block=0, chunk=None):
    """Read every Deposit commitment of a live instance via ``eth_getLogs`` (read-only).

    Returns the commitments in leaf-index order. ``chunk`` scans in fixed block windows
    for RPCs that cap ``eth_getLogs`` ranges.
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
    """Rebuild the tree over the deposit's curve and return ``(tree, leaf_index)``.

    `leaves` is the ordered list of deposit commitments; if omitted it is read from the
    contract's events (single-deposit fallback, see :func:`leaves_from_contract`).
    """
    curve = deposit["curve"]
    if not quiet:
        print("Getting current state from tornado contract")
    if leaves is None:
        # before any other call: boa only keeps the logs of the last computation
        leaves = leaves_from_contract(tornado)
    leaves = [int(x) for x in leaves]
    field = tornado.FIELD_SIZE()
    if field != get_curve(curve).scalar_field:
        raise ProofError(f"This Tornado instance does not work over {curve} (field size {field})")
    tree = MerkleTree(height, leaves, curve=curve)

    if not tornado.isKnownRoot(tree.root().to_bytes(32, "big")):
        raise ProofError("Merkle tree is corrupted (the rebuilt root is not known to the contract)")
    if tornado.isSpent(deposit["nullifierHash"].to_bytes(32, "big")):
        raise ProofError("The note is already spent")
    try:
        leaf_index = leaves.index(deposit["commitment"])
    except ValueError:
        raise ProofError("The deposit is not found in the tree") from None
    return tree, leaf_index


def prove(inputs, curve, keys=None, quiet=False) -> bytes:
    """Prove the withdraw circuit for ``inputs`` (from :func:`tornadopy.v2.withdraw_inputs`)
    and check the proof locally; returns the proof bytes."""
    pk, vk = keys or trusted_setup.load_keys(curve, quiet=quiet)
    if not quiet:
        print(f"Generating SNARK proof (groth16py, {curve})")
    try:
        proof = groth16py.prove(pk, inputs)
    except groth16py.WitnessError as exc:
        raise ProofError(
            "The withdrawal inputs do not satisfy the withdraw circuit (wrong note, root, "
            f"path or public inputs): {exc}"
        ) from exc
    if not groth16py.Verifier(vk).verify(proof, v2.public_inputs(inputs)):
        raise ProofError("Generated proof failed local groth16py verification; refusing to submit it")
    if not quiet:
        print("Proof verified locally (groth16py)")
    return proof


def generate_proof(tornado, deposit, recipient, relayer=0, fee=0, refund=0,
                   leaves=None, height=MERKLE_TREE_HEIGHT, keys=None, quiet=False):
    """Generate the withdrawal proof and the public args for ``deposit`` (a v2 deposit).

    Returns ``{"proof": "0x...", "args": [root, nullifierHash, recipient, relayer, fee,
    refund] (hex), "curve": ...}``, the shape the original client and relayers use.
    """
    tree, leaf_index = generate_merkle_proof(tornado, deposit, leaves=leaves, height=height, quiet=quiet)
    inputs = v2.withdraw_inputs(
        deposit, tree, leaf_index, recipient=_int(recipient), relayer=_int(relayer),
        fee=int(fee), refund=int(refund),
    )
    proof = prove(inputs, deposit["curve"], keys=keys, quiet=quiet)
    pub = v2.public_inputs(inputs)
    args = [to_hex(pub[0]), to_hex(pub[1]), to_hex(pub[2], 20), to_hex(pub[3], 20), to_hex(pub[4]), to_hex(pub[5])]
    return {"proof": "0x" + proof.hex(), "args": args, "curve": deposit["curve"]}


def withdraw_args(proof_data) -> tuple:
    """Positional arguments of ``Tornado.withdraw`` from :func:`generate_proof`'s result."""
    a = proof_data["args"]
    return (
        bytes.fromhex(proof_data["proof"][2:]),
        bytes.fromhex(a[0][2:]),
        bytes.fromhex(a[1][2:]),
        _checksum(a[2]),
        _checksum(a[3]),
        int(a[4], 16),
        int(a[5], 16),
    )


def _int(x) -> int:
    """An address (hex string, boa ``Address``) or an int, as an int."""
    return int(x, 16) if isinstance(x, str) else int(x)


def _checksum(hex_addr: str) -> str:
    return to_checksum_address(hex_addr)
