import time
from web3 import Web3
from eth_utils import to_hex

async def print_eth_balance(address, name):
    """Print ETH balance for an address"""
    balance = Web3.eth.get_balance(address)
    print(f"{name} ETH balance is {Web3.from_wei(balance, 'ether')}")

async def print_erc20_balance(address, name, token_address, erc20_contract):
    """Print ERC20 token balance for an address"""
    balance = erc20_contract.functions.balanceOf(address).call()
    print(f"{name} Token Balance is {Web3.from_wei(balance, 'ether')}")

def from_decimals(amount, decimals):
    """Convert from decimal representation to wei"""
    return int(float(amount) * (10 ** decimals))

def to_decimals(value, decimals, fixed=False):
    """Convert from wei to decimal representation"""
    decimal_value = float(value) / (10 ** decimals)
    if fixed:
        return f"{decimal_value:.{decimals}f}"
    return str(decimal_value)

def wait_for_tx_receipt(web3, tx_hash, attempts=60, delay=1):
    """Wait for transaction receipt"""
    for _ in range(attempts):
        receipt = web3.eth.get_transaction_receipt(tx_hash)
        if receipt is not None:
            return receipt
        time.sleep(delay)
    raise Exception(f"Transaction {to_hex(tx_hash)} not mined after {attempts} attempts")

def parse_note(note_string):
    """Parse a note string into deposit data"""
    try:
        # Format: tornado-{currency}-{amount}-{netId}-{note}
        parts = note_string.split('-')
        if len(parts) != 5 or parts[0] != 'tornado':
            return None
        
        currency = parts[1]
        amount = parts[2]
        net_id = parts[3]
        note = parts[4]
        
        # Convert note to bytes
        note_bytes = bytes.fromhex(note[2:])  # Remove '0x' prefix
        
        # Extract nullifier and secret
        nullifier = int.from_bytes(note_bytes[:31], 'little')
        secret = int.from_bytes(note_bytes[31:], 'little')
        
        return {
            'currency': currency,
            'amount': amount,
            'netId': net_id,
            'nullifier': nullifier,
            'secret': secret,
            'note': note_string
        }
    except Exception:
        return None