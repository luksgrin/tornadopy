#!/usr/bin/env python3
import os
import click
import json
from dotenv import load_dotenv
from web3 import Web3
from eth_account import Account
from .config import get_config
from .crypto import create_deposit, generate_proof
from .utils import (
    print_eth_balance,
    print_erc20_balance,
    from_decimals,
    to_decimals,
    wait_for_tx_receipt,
    parse_note,
)

load_dotenv()

# Initialize Web3
web3 = None
tornado = None
erc20 = None
sender_account = None
net_id = None
MERKLE_TREE_HEIGHT = 20
ETH_AMOUNT = "100"
TOKEN_AMOUNT = "1000000000000000000"
PRIVATE_KEY = os.getenv("PRIVATE_KEY")

def initialize(rpc, currency, amount):
    """Initialize Web3 and contracts"""
    global web3, tornado, erc20, sender_account, net_id
    
    if not rpc:
        rpc = os.getenv("RPC_URL", "http://localhost:8545")
    
    web3 = Web3(Web3.HTTPProvider(rpc))
    if not web3.is_connected():
        raise click.ClickException("Failed to connect to Ethereum node")
    
    net_id = web3.eth.chain_id
    config = get_config(net_id)
    
    if not PRIVATE_KEY:
        raise click.ClickException("PRIVATE_KEY environment variable is not set")
    
    sender_account = Account.from_key(PRIVATE_KEY).address
    
    if currency == 'eth':
        tornado_address = config['eth']['instanceAddress'][str(float(amount))]
        tornado = web3.eth.contract(
            address=tornado_address,
            abi=json.load(open('out/Tornado.sol/Tornado.json'))['abi']
        )
    else:
        token_config = config[currency]
        tornado_address = token_config['instanceAddress'][amount]
        erc20_address = token_config['tokenAddress']
        
        tornado = web3.eth.contract(
            address=tornado_address,
            abi=json.load(open('out/Tornado.sol/Tornado.json'))['abi']
        )
        erc20 = web3.eth.contract(
            address=erc20_address,
            abi=json.load(open('out/ERC20Mock.sol/ERC20Mock.json'))['abi']
        )
    
    click.echo(f"Initialized with network ID: {net_id}")
    click.echo(f"Sender account: {sender_account}")

@click.group()
def cli():
    """Tornado Cash CLI - A privacy solution for Ethereum"""
    pass

@cli.command()
@click.option('--rpc', help='Ethereum RPC URL')
@click.option('--currency', required=True, help='Currency to deposit (eth, dai, usdc, etc.)')
@click.option('--amount', required=True, help='Amount to deposit')
def deposit(rpc, currency, amount):
    """Make a deposit to Tornado Cash"""
    # Initialize first
    initialize(rpc, currency, amount)
    
    deposit_data = create_deposit(web3)
    note = deposit_data['note']
    click.echo(f"Your note: {note}")
    
    if currency == 'eth':
        value = from_decimals(amount, 18)
        click.echo(f"Amount: {amount}")
        click.echo(f"Value: {value}")
        click.echo(f"Tornado: {tornado.address}")
        
        # Get the current nonce
        nonce = web3.eth.get_transaction_count(sender_account)
        
        # Convert commitment to bytes32
        commitment_bytes = deposit_data['commitment'].to_bytes(32, 'big')
        
        tx = tornado.functions.deposit(commitment_bytes).build_transaction({
            'from': sender_account,
            'value': value,
            'gas': 2000000,
            'nonce': nonce,
            'chainId': web3.eth.chain_id
        })
        
        signed_tx = web3.eth.account.sign_transaction(tx, PRIVATE_KEY)
        tx_hash = web3.eth.send_raw_transaction(signed_tx.raw_transaction)
        receipt = wait_for_tx_receipt(web3, tx_hash)
        print('tx', tx)
        print('receipt', receipt)
        
        if receipt['status'] == 1:
            click.echo("Deposit successful!")
        else:
            click.echo("Deposit failed!")
    else:
        # Handle token deposits
        if not erc20:
            raise click.ClickException("ERC20 contract not initialized")
        
        # Approve tokens
        allowance = erc20.functions.allowance(sender_account, tornado.address).call()
        if allowance < int(amount):
            click.echo("Approving tokens for deposit")
            tx = erc20.functions.approve(tornado.address, amount).build_transaction({
                'from': sender_account,
                'gas': 1000000
            })
            signed_tx = web3.eth.account.sign_transaction(tx, PRIVATE_KEY)
            tx_hash = web3.eth.send_raw_transaction(signed_tx.rawTransaction)
            wait_for_tx_receipt(web3, tx_hash)
        
        # Make deposit
        click.echo("Submitting deposit transaction")
        tx = tornado.functions.deposit(deposit_data['commitment']).build_transaction({
            'from': sender_account,
            'gas': 2000000
        })
        signed_tx = web3.eth.account.sign_transaction(tx, PRIVATE_KEY)
        tx_hash = web3.eth.send_raw_transaction(signed_tx.rawTransaction)
        receipt = wait_for_tx_receipt(web3, tx_hash)
        
        if receipt['status'] == 1:
            click.echo("Deposit successful!")
        else:
            click.echo("Deposit failed!")

@cli.command()
@click.option('--rpc', help='Ethereum RPC URL')
@click.option('--note', required=True, help='Note to withdraw')
@click.option('--recipient', required=True, help='Recipient address')
@click.option('--relayer-url', help='Relayer URL')
@click.option('--refund', default='0', help='Refund amount')
def withdraw(rpc, note, recipient, relayer_url, refund):
    """Withdraw funds from Tornado Cash"""
    # Parse note to get currency and amount
    deposit_data = parse_note(note)
    if not deposit_data:
        raise click.ClickException("Invalid note format")
    
    # Initialize with the currency and amount from the note
    initialize(rpc, deposit_data['currency'], deposit_data['amount'])
    
    if relayer_url:
        # Handle relayer withdrawal
        pass
    else:
        # Direct withdrawal
        proof_data = generate_proof(deposit_data, recipient)
        
        tx = tornado.functions.withdraw(
            proof_data['proof'],
            proof_data['root'],
            proof_data['nullifierHash'],
            recipient,
            Web3.to_checksum_address('0x0000000000000000000000000000000000000000'),
            0,
            0
        ).build_transaction({
            'from': sender_account,
            'gas': 2000000
        })
        
        signed_tx = web3.eth.account.sign_transaction(tx, PRIVATE_KEY)
        tx_hash = web3.eth.send_raw_transaction(signed_tx.rawTransaction)
        receipt = wait_for_tx_receipt(web3, tx_hash)
        
        if receipt['status'] == 1:
            click.echo("Withdrawal successful!")
        else:
            click.echo("Withdrawal failed!")

def main():
    cli()

if __name__ == '__main__':
    main()