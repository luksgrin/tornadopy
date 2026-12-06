"""Minimal standalone deposit+withdraw demo, fully in-process via boa.

Run ``tornado-demo``. It deploys a fresh ETH Tornado stack (MiMCSponge hasher,
Groth16 verifier, ETHTornado), deposits one note, then immediately withdraws it to a
fresh recipient — a self-contained proof that the whole pipeline works, no chain needed.
"""
import sys
from pathlib import Path

import boa

from .crypto import create_deposit
from .proof import generate_proof
from .utils import build_note, from_decimals, parse_note, to_decimals

_ROOT = Path(__file__).resolve().parents[2]
_CONTRACTS = _ROOT / "contracts"
AMOUNT = "0.1"


def main():
    sys.path.insert(0, str(_ROOT))
    from script.runtime_bytecode_handler import RuntimeBytecodeHandler

    boa.env.set_balance(boa.env.eoa, 10**20)
    hasher = RuntimeBytecodeHandler(
        str(_CONTRACTS / "MiMCSponge_bytecode.json"),
        interface_path=str(_CONTRACTS / "interfaces" / "IHasher.vyi"),
    ).deploy()
    verifier = boa.load(str(_CONTRACTS / "Verifier.vy"))
    denomination = from_decimals(AMOUNT, 18)
    tornado = boa.load(str(_CONTRACTS / "ETHTornado.vy"), verifier.address, hasher.address, denomination, 20)
    net_id = boa.env.evm.patch.chain_id

    # Deposit
    deposit = create_deposit()
    note = build_note("eth", AMOUNT, net_id, deposit["preimage"])
    print("Sending deposit transaction...")
    tornado.deposit(deposit["commitment"].to_bytes(32, "big"), value=denomination)
    print(f"Deposited note: {note}")

    # Withdraw
    parsed = parse_note(note)
    recipient = boa.env.generate_address()
    proof_data = generate_proof(tornado, parsed["deposit"], str(recipient))
    args = proof_data["proof"], proof_data["args"]
    print("Sending withdrawal transaction...")
    proof, pub = args
    tornado.withdraw(
        bytes.fromhex(proof[2:]),
        bytes.fromhex(pub[0][2:]),
        bytes.fromhex(pub[1][2:]),
        recipient,
        "0x0000000000000000000000000000000000000000",
        int(pub[4], 16),
        int(pub[5], 16),
    )
    print(f"Done — recipient {recipient} received {to_decimals(boa.env.get_balance(recipient), 18)} ETH")


if __name__ == "__main__":
    main()
