"""Helper utilities: hex/decimal conversion and balance printing (boa-based).

Note strings live in :mod:`tornadopy.note` (v2) and :mod:`tornadopy.legacy.note`.
"""
from decimal import Decimal

import boa
from eth_utils import to_checksum_address


def to_hex(number, length=32):
    """Big-endian hex string padded to `length` bytes."""
    if isinstance(number, (bytes, bytearray)):
        raw = bytes(number).hex()
    else:
        raw = format(int(number), "x")
    return "0x" + raw.rjust(length * 2, "0")


def print_eth_balance(address, name):
    """Print the ETH balance of an address (reads the active boa env)."""
    balance = boa.env.get_balance(to_checksum_address(address))
    print(f"{name} ETH balance is {to_decimals(balance, 18)}")


def print_erc20_balance(erc20, address, name):
    """Print the ERC20 token balance of an address (`erc20` is a boa contract)."""
    balance = erc20.balanceOf(to_checksum_address(address))
    print(f"{name} Token Balance is {to_decimals(balance, 18)}")


def from_decimals(amount, decimals=18):
    """Convert a human amount to base units (wei-like), losslessly."""
    scaled = Decimal(str(amount)) * (Decimal(10) ** decimals)
    if scaled != scaled.to_integral_value():
        raise ValueError(f"{amount} has more than {decimals} decimal places")
    return int(scaled)


def to_decimals(value, decimals=18, fixed=None):
    """Convert base units back to a human-readable string."""
    value = Decimal(int(value)) / (Decimal(10) ** decimals)
    text = format(value.normalize(), "f")
    if fixed is not None:
        text = text[:fixed]
    return text
