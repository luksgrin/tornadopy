"""Minimal standalone deposit+withdraw demo, ported from src/minimal-demo.js.

Configure via env vars, then run ``tornado-demo``. It deposits one note and
immediately withdraws it back to the sender.
"""
import os

from dotenv import load_dotenv
from eth_account import Account
from web3 import Web3

from .crypto import create_deposit
from .proof import generate_proof
from .utils import build_note, from_decimals, parse_note, wait_for_tx_receipt

load_dotenv()

RPC_URL = os.getenv("RPC_URL", "https://kovan.infura.io/v3/0279e3bdf3ee49d0b547c643c2ef78ef")
PRIVATE_KEY = os.getenv("PRIVATE_KEY", "ad5b6eb7ee88173fa43dedcff8b1d9024d03f6307a1143ecf04bea8ed40f283f")
CONTRACT_ADDRESS = os.getenv("DEMO_CONTRACT", "0xD6a6AC46d02253c938B96D12BE439F570227aE8E")
AMOUNT = os.getenv("DEMO_AMOUNT", "1")

_ABI_PATH = "ETHTornado.sol/ETHTornado.json"


def _load_abi():
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    with open(root / "out" / _ABI_PATH) as fh:
        return json.load(fh)["abi"]


def main():
    web3 = Web3(Web3.HTTPProvider(RPC_URL))
    if not web3.is_connected():
        raise SystemExit(f"Failed to connect to {RPC_URL}")

    net_id = web3.eth.chain_id
    account = Account.from_key(PRIVATE_KEY)
    contract = web3.eth.contract(
        address=Web3.to_checksum_address(CONTRACT_ADDRESS), abi=_load_abi()
    )

    ctx = {
        "web3": web3, "net_id": net_id, "is_local": net_id > 42,
        "account": account.address, "private_key": PRIVATE_KEY, "tornado": contract, "erc20": None,
    }

    # Deposit
    deposit = create_deposit()
    note = build_note("eth", AMOUNT, net_id, deposit["preimage"])
    print("Sending deposit transaction...")
    value = from_decimals(AMOUNT, 18)
    tx = contract.functions.deposit(deposit["commitment"].to_bytes(32, "big")).build_transaction({
        "from": account.address, "value": value, "gas": 2_000_000,
        "nonce": web3.eth.get_transaction_count(account.address), "chainId": net_id,
    })
    signed = web3.eth.account.sign_transaction(tx, PRIVATE_KEY)
    tx_hash = web3.eth.send_raw_transaction(signed.raw_transaction)
    wait_for_tx_receipt(web3, tx_hash)
    print(f"Deposited note: {note}")

    # Withdraw
    parsed = parse_note(note)
    proof_data = generate_proof(contract, parsed["deposit"], account.address)
    print("Sending withdrawal transaction...")
    args = proof_data["args"]
    wtx = contract.functions.withdraw(
        Web3.to_bytes(hexstr=proof_data["proof"]),
        Web3.to_bytes(hexstr=args[0]),
        Web3.to_bytes(hexstr=args[1]),
        Web3.to_checksum_address(args[2]),
        Web3.to_checksum_address(args[3]),
        int(args[4], 16),
        int(args[5], 16),
    ).build_transaction({
        "from": account.address, "gas": 1_000_000,
        "nonce": web3.eth.get_transaction_count(account.address), "chainId": net_id,
    })
    signed_w = web3.eth.account.sign_transaction(wtx, PRIVATE_KEY)
    w_hash = web3.eth.send_raw_transaction(signed_w.raw_transaction)
    wait_for_tx_receipt(web3, w_hash)
    print("Done")


if __name__ == "__main__":
    main()
