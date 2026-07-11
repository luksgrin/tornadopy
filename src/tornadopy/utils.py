"""Helper utilities ported from cli.js (formatting, note parsing, balances)."""
import re
import time
from decimal import Decimal
from web3 import Web3

from .crypto import create_deposit

# tornado-<currency>-<amount>-<netId>-0x<124 hex chars>
_NOTE_RE = re.compile(
    r"tornado-(?P<currency>\w+)-(?P<amount>[\d.]+)-(?P<netId>\d+)-0x(?P<note>[0-9a-fA-F]{124})"
)


def to_hex(number, length=32):
    """Big-endian hex string padded to `length` bytes (cli.js ``toHex``)."""
    if isinstance(number, (bytes, bytearray)):
        raw = bytes(number).hex()
    else:
        raw = format(int(number), "x")
    return "0x" + raw.rjust(length * 2, "0")


def print_eth_balance(web3, address, name):
    """Print ETH balance for an address."""
    balance = web3.eth.get_balance(Web3.to_checksum_address(address))
    print(f"{name} ETH balance is {web3.from_wei(balance, 'ether')}")


def print_erc20_balance(web3, erc20_contract, address, name):
    """Print ERC20 token balance for an address."""
    balance = erc20_contract.functions.balanceOf(Web3.to_checksum_address(address)).call()
    print(f"{name} Token Balance is {web3.from_wei(balance, 'ether')}")


def from_decimals(amount, decimals=18):
    """Convert a human amount to base units (wei-like), losslessly."""
    scaled = Decimal(str(amount)) * (Decimal(10) ** decimals)
    if scaled != scaled.to_integral_value():
        raise ValueError(f"{amount} has more than {decimals} decimal places")
    return int(scaled)


def to_decimals(value, decimals=18, fixed=None):
    """Convert base units back to a human-readable string (cli.js ``toDecimals``)."""
    value = Decimal(int(value)) / (Decimal(10) ** decimals)
    text = format(value.normalize(), "f")
    if fixed is not None:
        text = text[:fixed]
    return text


def wait_for_tx_receipt(web3, tx_hash, attempts=60, delay=1):
    """Poll for a transaction receipt until it is mined."""
    for _ in range(attempts):
        try:
            receipt = web3.eth.get_transaction_receipt(tx_hash)
        except Exception:
            receipt = None
        if receipt is not None and receipt.get("blockNumber") is not None:
            return receipt
        time.sleep(delay)
    raise TimeoutError(f"Transaction {to_hex(tx_hash)} was not mined after {attempts} attempts")


def parse_note(note_string):
    """Parse a Tornado note into (currency, amount, net_id, deposit).

    Mirrors cli.js ``parseNote``; raises ValueError on malformed input.
    """
    match = _NOTE_RE.search(note_string)
    if not match:
        raise ValueError("The note has invalid format")

    buf = bytes.fromhex(match.group("note"))
    nullifier = int.from_bytes(buf[:31], "little")
    secret = int.from_bytes(buf[31:62], "little")
    deposit = create_deposit(nullifier, secret)

    return {
        "currency": match.group("currency"),
        "amount": match.group("amount"),
        "netId": int(match.group("netId")),
        "deposit": deposit,
    }


def build_note(currency, amount, net_id, preimage):
    """Assemble the note string for a freshly created deposit (cli.js ``deposit``)."""
    return f"tornado-{currency}-{amount}-{net_id}-{to_hex(preimage, 62)}"
