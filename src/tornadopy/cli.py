#!/usr/bin/env python3
"""Tornado Cash command-line client, ported from src/cli.js."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import click
import requests
from dotenv import load_dotenv
from eth_account import Account
from web3 import Web3

from .config import get_config
from .crypto import create_deposit
from .proof import generate_proof
from .utils import (
    build_note,
    from_decimals,
    parse_note,
    print_erc20_balance,
    print_eth_balance,
    to_hex,
    wait_for_tx_receipt,
)

load_dotenv()

_ROOT = Path(__file__).resolve().parents[2]
_ZERO_ADDRESS = "0x0000000000000000000000000000000000000000"


def _abi(artifact):
    with open(_ROOT / "out" / artifact) as fh:
        return json.load(fh)["abi"]


def initialize(rpc, currency, amount, note_net_id=None):
    """Connect to the node and resolve the tornado (and optional ERC20) contracts."""
    rpc = rpc or os.getenv("RPC_URL", "http://localhost:8545")
    web3 = Web3(Web3.HTTPProvider(rpc))
    if not web3.is_connected():
        raise click.ClickException(f"Failed to connect to Ethereum node at {rpc}")

    net_id = web3.eth.chain_id
    if note_net_id is not None and int(note_net_id) != net_id:
        raise click.ClickException(
            "This note is for a different network. Specify the --rpc option explicitly."
        )

    config = get_config(net_id)
    is_local = net_id > 42

    private_key = os.getenv("PRIVATE_KEY")
    if private_key:
        account = Account.from_key(private_key).address
    elif is_local:
        accounts = web3.eth.accounts
        if not accounts:
            raise click.ClickException("No unlocked accounts available on the local node")
        account = accounts[0]
    else:
        raise click.ClickException("PRIVATE_KEY environment variable is not set")

    if currency == "eth":
        try:
            tornado_address = config["eth"]["instanceAddress"][amount]
        except KeyError:
            raise click.ClickException(
                "There is no such tornado instance, check the currency and amount you provide"
            )
    else:
        try:
            tornado_address = config[currency]["instanceAddress"][amount]
        except KeyError:
            raise click.ClickException(
                "There is no such tornado instance, check the currency and amount you provide"
            )

    tornado = web3.eth.contract(
        address=Web3.to_checksum_address(tornado_address), abi=_abi("ETHTornado.sol/ETHTornado.json")
    )
    erc20 = None
    if currency != "eth":
        erc20 = web3.eth.contract(
            address=Web3.to_checksum_address(currency), abi=_abi("ERC20Mock.sol/ERC20Mock.json")
        )

    return {
        "web3": web3,
        "net_id": net_id,
        "is_local": is_local,
        "account": Web3.to_checksum_address(account),
        "private_key": private_key,
        "tornado": tornado,
        "erc20": erc20,
    }


def _send(ctx, func, value=0, gas=2_000_000):
    """Send a contract call, signing with PRIVATE_KEY or via an unlocked account."""
    web3 = ctx["web3"]
    if ctx["private_key"]:
        tx = func.build_transaction({
            "from": ctx["account"],
            "value": value,
            "gas": gas,
            "nonce": web3.eth.get_transaction_count(ctx["account"]),
            "chainId": ctx["net_id"],
        })
        signed = web3.eth.account.sign_transaction(tx, ctx["private_key"])
        tx_hash = web3.eth.send_raw_transaction(signed.raw_transaction)
    else:
        tx_hash = func.transact({"from": ctx["account"], "value": value, "gas": gas})
    return wait_for_tx_receipt(web3, tx_hash)


def do_deposit(ctx, currency, amount, quiet=False):
    """Create a note and submit a deposit; returns the note string."""
    deposit = create_deposit()
    note = build_note(currency, amount, ctx["net_id"], deposit["preimage"])
    if quiet:
        click.echo(note)
    else:
        click.echo(f"Your note: {note}")

    tornado = ctx["tornado"]
    commitment = deposit["commitment"].to_bytes(32, "big")

    if currency == "eth":
        value = from_decimals(amount, 18)
        if not quiet:
            print_eth_balance(ctx["web3"], tornado.address, "Tornado")
            print_eth_balance(ctx["web3"], ctx["account"], "Sender account")
            click.echo(f"Amount: {amount}")
            click.echo(f"Value: {value}")
        receipt = _send(ctx, tornado.functions.deposit(commitment), value=value)
        if not quiet:
            print_eth_balance(ctx["web3"], tornado.address, "Tornado")
            print_eth_balance(ctx["web3"], ctx["account"], "Sender account")
    else:
        erc20 = ctx["erc20"]
        if erc20 is None:
            raise click.ClickException("ERC20 contract not initialized")
        base_amount = int(amount)
        if ctx["is_local"]:
            if not quiet:
                click.echo("Minting some test tokens to deposit")
            try:
                _send(ctx, erc20.functions.mint(ctx["account"], base_amount))
            except Exception:
                click.echo(
                    f"Error minting tokens. Check that the ERC20 at {currency} has a public "
                    f"mint(address,uint256)."
                )
        allowance = erc20.functions.allowance(ctx["account"], tornado.address).call()
        if allowance < base_amount:
            if not quiet:
                click.echo("Approving tokens for deposit")
            _send(ctx, erc20.functions.approve(tornado.address, base_amount), gas=1_000_000)
        if not quiet:
            click.echo("Submitting deposit transaction")
        receipt = _send(ctx, tornado.functions.deposit(commitment))

    if not quiet:
        click.echo("Deposit successful!" if receipt["status"] == 1 else "Deposit failed!")
    return note


def do_withdraw(ctx, deposit, currency, amount, recipient, relayer_url=None, refund="0", quiet=False):
    """Withdraw a note to `recipient`, directly or through a relayer."""
    if currency == "eth" and refund != "0":
        raise click.ClickException("The ETH refund is supposed to be 0 for ETH withdrawals")
    refund_wei = from_decimals(refund, 18)
    web3 = ctx["web3"]
    recipient = Web3.to_checksum_address(recipient)

    if relayer_url:
        if relayer_url.endswith(".eth"):
            raise click.ClickException("ENS resolving is not supported; provide the relayer DNS name")
        status = requests.get(relayer_url + "/status").json()
        relayer_address = status["relayerAddress"]
        click.echo(f"Relay address: {relayer_address}")
        proof_data = generate_proof(
            ctx["tornado"], deposit, recipient, relayer=relayer_address, refund=refund_wei, quiet=quiet
        )
        click.echo("Sending withdraw transaction through relay")
        resp = requests.post(
            relayer_url + "/relay",
            json={"contract": ctx["tornado"].address, "proof": proof_data["proof"], "args": proof_data["args"]},
        ).json()
        receipt = wait_for_tx_receipt(web3, resp["txHash"])
        click.echo(f"Transaction mined in block {receipt['blockNumber']}")
    else:
        proof_data = generate_proof(ctx["tornado"], deposit, recipient, refund=refund_wei, quiet=quiet)
        if not quiet:
            click.echo("Submitting withdraw transaction")
        proof, args = proof_data["proof"], proof_data["args"]
        func = ctx["tornado"].functions.withdraw(
            Web3.to_bytes(hexstr=proof),
            Web3.to_bytes(hexstr=args[0]),
            Web3.to_bytes(hexstr=args[1]),
            Web3.to_checksum_address(args[2]),
            Web3.to_checksum_address(args[3]),
            int(args[4], 16),
            int(args[5], 16),
        )
        receipt = _send(ctx, func, value=refund_wei, gas=1_000_000)
        if receipt["status"] != 1:
            raise click.ClickException(
                f"Withdrawal transaction reverted ({to_hex(receipt['transactionHash'])})"
            )
        if not quiet:
            click.echo(f"The transaction hash is {to_hex(receipt['transactionHash'])}")
    if not quiet:
        click.echo("Done")


def load_deposit_data(ctx, deposit):
    events = ctx["tornado"].events.Deposit.get_logs(
        from_block=0, argument_filters={"commitment": deposit["commitment"].to_bytes(32, "big")}
    )
    if not events:
        raise click.ClickException("There is no related deposit, the note is invalid")
    ev = events[0]
    tx_hash = ev["transactionHash"]
    block = ctx["web3"].eth.get_block(ev["blockHash"])
    receipt = ctx["web3"].eth.get_transaction_receipt(tx_hash)
    return {
        "timestamp": block["timestamp"],
        "txHash": to_hex(tx_hash),
        "isSpent": ctx["tornado"].functions.isSpent(deposit["nullifierHash"].to_bytes(32, "big")).call(),
        "from": receipt["from"],
        "commitment": deposit["commitmentHex"],
    }


def load_withdrawal_data(ctx, deposit):
    events = ctx["tornado"].events.Withdrawal.get_logs(from_block=0)
    nullifier = deposit["nullifierHash"].to_bytes(32, "big")
    match = next((e for e in events if e["args"]["nullifierHash"] == nullifier), None)
    if match is None:
        return None
    block = ctx["web3"].eth.get_block(match["blockHash"])
    return {
        "txHash": to_hex(match["transactionHash"]),
        "to": match["args"]["to"],
        "timestamp": block["timestamp"],
        "nullifier": deposit["nullifierHex"],
        "fee": match["args"]["fee"],
    }


def _fmt_ts(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


@click.group()
@click.option("-r", "--rpc", default=None, help="The RPC the CLI should interact with")
@click.option("-R", "--relayer", default=None, help="Withdraw via relayer")
@click.option("-q", "--quiet", is_flag=True, default=False, help="Quiet mode")
@click.pass_context
def cli(ctx, rpc, relayer, quiet):
    """Tornado Cash CLI - A privacy solution for Ethereum."""
    ctx.obj = {"rpc": rpc, "relayer": relayer, "quiet": quiet}


@cli.command()
@click.argument("currency")
@click.argument("amount")
@click.pass_context
def deposit(ctx, currency, amount):
    """Submit a deposit of CURRENCY (eth|dai|...) and AMOUNT; prints the note."""
    currency = currency.lower()
    state = initialize(ctx.obj["rpc"], currency, amount)
    do_deposit(state, currency, amount, quiet=ctx.obj["quiet"])


@cli.command()
@click.argument("note")
@click.argument("recipient")
@click.argument("eth_purchase", required=False, default="0")
@click.pass_context
def withdraw(ctx, note, recipient, eth_purchase):
    """Withdraw a NOTE to RECIPIENT (optionally buying ETH_purchase ETH for gas)."""
    parsed = parse_note(note)
    state = initialize(ctx.obj["rpc"], parsed["currency"], parsed["amount"], note_net_id=parsed["netId"])
    do_withdraw(
        state, parsed["deposit"], parsed["currency"], parsed["amount"], recipient,
        relayer_url=ctx.obj["relayer"], refund=eth_purchase, quiet=ctx.obj["quiet"],
    )


@cli.command()
@click.argument("address")
@click.argument("token_address", required=False, default=None)
@click.pass_context
def balance(ctx, address, token_address):
    """Check ETH and (optionally) ERC20 balance of ADDRESS."""
    state = initialize(ctx.obj["rpc"], "eth", "0.1")
    print_eth_balance(state["web3"], address, "")
    if token_address:
        erc20 = state["web3"].eth.contract(
            address=Web3.to_checksum_address(token_address), abi=_abi("ERC20Mock.sol/ERC20Mock.json")
        )
        print_erc20_balance(state["web3"], erc20, address, f"ERC20 token at {token_address}")


@cli.command()
@click.argument("note")
@click.pass_context
def compliance(ctx, note):
    """Show the deposit and withdrawal of NOTE (proof of asset origin)."""
    parsed = parse_note(note)
    currency, amount = parsed["currency"], parsed["amount"]
    state = initialize(ctx.obj["rpc"], currency, amount, note_net_id=parsed["netId"])
    deposit = parsed["deposit"]

    info = load_deposit_data(state, deposit)
    click.echo("\n=============Deposit=================")
    click.echo(f"Deposit     : {amount} {currency}")
    click.echo(f"Date        : {_fmt_ts(info['timestamp'])}")
    click.echo(f"From        : {info['from']}")
    click.echo(f"Transaction : {info['txHash']}")
    click.echo(f"Commitment  : {info['commitment']}")
    click.echo(f"Spent       : {info['isSpent']}")

    wd = load_withdrawal_data(state, deposit)
    click.echo("\n=============Withdrawal==============")
    if wd is None:
        click.echo("Withdrawal  : not found")
        return
    click.echo(f"Relayer Fee : {wd['fee']}")
    click.echo(f"Date        : {_fmt_ts(wd['timestamp'])}")
    click.echo(f"To          : {wd['to']}")
    click.echo(f"Transaction : {wd['txHash']}")
    click.echo(f"Nullifier   : {wd['nullifier']}")


@cli.command()
@click.pass_context
def test(ctx):
    """Automated ETH deposit-withdraw round trip (against a local node)."""
    currency, amount = "eth", "0.1"
    click.echo("Start performing ETH deposit-withdraw test")
    state = initialize(ctx.obj["rpc"], currency, amount)
    note = do_deposit(state, currency, amount, quiet=ctx.obj["quiet"])
    parsed = parse_note(note)
    do_withdraw(
        state, parsed["deposit"], currency, amount, state["account"],
        relayer_url=ctx.obj["relayer"], quiet=ctx.obj["quiet"],
    )


def main():
    cli()


if __name__ == "__main__":
    main()
