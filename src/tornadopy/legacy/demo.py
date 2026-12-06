"""LEGACY standalone deposit+withdraw demo (BN254 / Pedersen), fully in-process via boa.

Run ``tornado-demo --legacy``. It deploys a fresh legacy ETH Tornado stack (MiMCSponge
hasher, the original Groth16 verifier, LegacyETHTornado), deposits one note, then
withdraws it to a fresh recipient, proving with the original Tornado keys. Kept to show
the original flow; the default ``tornado-demo`` runs v2.
"""
import boa

from ..paths import INTERFACES, LEGACY_CONTRACTS
from ..runtime_bytecode import RuntimeBytecodeHandler
from ..utils import from_decimals, to_decimals
from . import warn
from .crypto import create_deposit
from .note import build_note, parse_note
from .proof import generate_proof

_CONTRACTS = LEGACY_CONTRACTS
AMOUNT = "0.1"


def main():
    warn()
    boa.env.set_balance(boa.env.eoa, 10**20)
    hasher = RuntimeBytecodeHandler(
        str(_CONTRACTS / "MiMCSponge_bytecode.json"),
        interface_path=str(INTERFACES / "IHasher.vyi"),
    ).deploy()
    verifier = boa.load(str(_CONTRACTS / "LegacyVerifier.vy"))
    denomination = from_decimals(AMOUNT, 18)
    tornado = boa.load(str(_CONTRACTS / "LegacyETHTornado.vy"), verifier.address, hasher.address, denomination, 20)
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
