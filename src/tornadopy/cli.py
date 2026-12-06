#!/usr/bin/env python3
"""tornadopy command-line client (v2): all chain interaction via titanoboa (boa).

The pairing curve is selected with ``--curve`` or ``TORNADO_CURVE`` (default
``bls12-381``). The original BN254 / Pedersen client is only reachable explicitly, as
``tornado-cli legacy ...``.

Educational project, not audited: do not use with real funds.
"""
import json
import os

import boa
import click
import requests
from dotenv import load_dotenv
from eth_account import Account
from eth_utils import to_checksum_address

from . import stack, trusted_setup
from .config import get_config
from .curves import CURVES, DEFAULT_CURVE, get_curve
from .note import NoteError, build_note, parse_note
from .proof import ProofError, fetch_deposit_leaves, generate_proof, withdraw_args
from .utils import (
    from_decimals,
    print_erc20_balance,
    print_eth_balance,
    to_decimals,
)
from .v2 import create_deposit

load_dotenv()

# Minimal ERC20 ABI for the deposit flow (mint is only used against local test tokens).
_ERC20_ABI = [
    {"type": "function", "name": "balanceOf", "stateMutability": "view",
     "inputs": [{"name": "a", "type": "address"}], "outputs": [{"name": "", "type": "uint256"}]},
    {"type": "function", "name": "allowance", "stateMutability": "view",
     "inputs": [{"name": "o", "type": "address"}, {"name": "s", "type": "address"}],
     "outputs": [{"name": "", "type": "uint256"}]},
    {"type": "function", "name": "approve", "stateMutability": "nonpayable",
     "inputs": [{"name": "s", "type": "address"}, {"name": "v", "type": "uint256"}],
     "outputs": [{"name": "", "type": "bool"}]},
    {"type": "function", "name": "mint", "stateMutability": "nonpayable",
     "inputs": [{"name": "a", "type": "address"}, {"name": "v", "type": "uint256"}], "outputs": []},
]

curve_option = click.option(
    "-c", "--curve", type=click.Choice(sorted(CURVES)), envvar="TORNADO_CURVE",
    default=DEFAULT_CURVE, show_default=True,
    help="Pairing curve of the v2 flow (env: TORNADO_CURVE).",
)


def _chain_id():
    try:
        return boa.env.get_chain_id()          # NetworkEnv (live RPC)
    except AttributeError:
        return boa.env.evm.patch.chain_id      # in-process pyevm


def _erc20_at(address):
    return boa.loads_abi(json.dumps(_ERC20_ABI), name="ERC20").at(to_checksum_address(address))


def _parse(note, curve):
    try:
        return parse_note(note, curve=curve)
    except NoteError as exc:
        raise click.ClickException(str(exc)) from None


def initialize(rpc, curve, currency, amount, note_net_id=None):
    """Set up the boa env and resolve the v2 Tornado (and optional ERC20) contracts."""
    rpc = rpc or os.getenv("RPC_URL")
    if rpc:
        boa.set_network_env(rpc)
        private_key = os.getenv("PRIVATE_KEY")
        if not private_key:
            raise click.ClickException("PRIVATE_KEY environment variable is not set")
        boa.env.add_account(Account.from_key(private_key), force_eoa=True)

    net_id = _chain_id()
    if note_net_id is not None and int(note_net_id) != net_id:
        raise click.ClickException(
            "This note is for a different network. Specify the --rpc option explicitly."
        )

    account = boa.env.eoa
    if account is None:
        raise click.ClickException("No account available; set PRIVATE_KEY and pass --rpc")

    config = get_config(net_id, curve)
    try:
        tornado_address = config[currency]["instanceAddress"][amount]
    except (KeyError, TypeError):
        raise click.ClickException(
            f"There is no {curve} tornado instance for {amount} {currency} on network {net_id} "
            "in deployments.json; deploy one with script/deploy.py, or check the currency, "
            "amount and --curve"
        )
    if not tornado_address:
        raise click.ClickException("There is no such tornado instance")

    tornado = stack.tornado_at(tornado_address, currency)
    try:
        stack.check_instance_curve(tornado, curve)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from None
    erc20 = None
    if currency != "eth":
        token = config.get(currency, {}).get("tokenAddress", currency)
        erc20 = _erc20_at(token)

    return {
        "net_id": net_id,
        "is_local": net_id > 42,
        "account": account,
        "tornado": tornado,
        "erc20": erc20,
        "rpc": rpc,
        "curve": get_curve(curve).id,
    }


def do_deposit(ctx, currency, amount, quiet=False):
    """Create a v2 note on the context's curve and submit a deposit; returns the note."""
    curve = ctx["curve"]
    deposit = create_deposit(curve=curve)
    note = build_note(curve, currency, amount, ctx["net_id"], deposit["preimage"])
    click.echo(note if quiet else f"Your note: {note}")

    tornado = ctx["tornado"]
    commitment = deposit["commitment"].to_bytes(32, "big")

    if currency == "eth":
        value = from_decimals(amount, 18)
        if not quiet:
            print_eth_balance(tornado.address, "Tornado")
            print_eth_balance(ctx["account"], "Sender account")
            click.echo(f"Amount: {amount}")
            click.echo(f"Value: {value}")
        tornado.deposit(commitment, value=value)
        if not quiet:
            print_eth_balance(tornado.address, "Tornado")
            print_eth_balance(ctx["account"], "Sender account")
    else:
        erc20 = ctx["erc20"]
        if erc20 is None:
            raise click.ClickException("ERC20 contract not initialized")
        base_amount = tornado.denomination()
        if ctx["is_local"]:
            if not quiet:
                click.echo("Minting some test tokens to deposit")
            try:
                erc20.mint(ctx["account"], base_amount)
            except Exception:
                click.echo(
                    "Error minting tokens. Check that the ERC20 has a public "
                    "mint(address,uint256)."
                )
        if erc20.allowance(ctx["account"], tornado.address) < base_amount:
            if not quiet:
                click.echo("Approving tokens for deposit")
            erc20.approve(tornado.address, base_amount)
        if not quiet:
            click.echo("Submitting deposit transaction")
        tornado.deposit(commitment)

    if not quiet:
        click.echo("Deposit successful!")
    return note


def do_withdraw(ctx, deposit, currency, amount, recipient, relayer_url=None, refund="0",
                leaves=None, quiet=False):
    """Withdraw a v2 note to `recipient`, directly or through a relayer."""
    if currency == "eth" and refund != "0":
        raise click.ClickException("The ETH refund is supposed to be 0 for ETH withdrawals")
    refund_wei = from_decimals(refund, 18)
    recipient = to_checksum_address(str(recipient))
    tornado = ctx["tornado"]
    if leaves is None and ctx.get("rpc"):
        # On a live instance, rebuild the tree from all Deposit events (eth_getLogs);
        # in-process the single-deposit fallback in generate_proof suffices.
        leaves = fetch_deposit_leaves(ctx["rpc"], tornado.address)

    try:
        if relayer_url:
            if relayer_url.endswith(".eth"):
                raise click.ClickException("ENS resolving is not supported; provide the relayer DNS name")
            status = requests.get(relayer_url + "/status").json()
            relayer_address = status["relayerAddress"]
            click.echo(f"Relay address: {relayer_address}")
            proof_data = generate_proof(tornado, deposit, recipient, relayer=relayer_address,
                                        refund=refund_wei, leaves=leaves, quiet=quiet)
            click.echo("Sending withdraw transaction through relay")
            resp = requests.post(
                relayer_url + "/relay",
                json={"contract": tornado.address, "proof": proof_data["proof"], "args": proof_data["args"]},
            ).json()
            click.echo(f"Relayer response: {resp}")
        else:
            proof_data = generate_proof(tornado, deposit, recipient, refund=refund_wei,
                                        leaves=leaves, quiet=quiet)
            if not quiet:
                click.echo("Submitting withdraw transaction")
            tornado.withdraw(*withdraw_args(proof_data), value=refund_wei)
    except ProofError as exc:
        raise click.ClickException(str(exc)) from None
    if not quiet:
        click.echo("Done")


def load_deposit_data(ctx, deposit):
    commitment = deposit["commitment"].to_bytes(32, "big")
    events = [e for e in ctx["tornado"].get_logs()
              if type(e).__name__ == "Deposit" and e.commitment == commitment]
    if not events:
        raise click.ClickException("There is no related deposit, the note is invalid")
    ev = events[0]
    return {
        "timestamp": ev.timestamp,
        "leafIndex": ev.leafIndex,
        "isSpent": ctx["tornado"].isSpent(deposit["nullifierHash"].to_bytes(32, "big")),
        "commitment": deposit["commitmentHex"],
    }


def load_withdrawal_data(ctx, deposit):
    nullifier = deposit["nullifierHash"].to_bytes(32, "big")
    match = next((e for e in ctx["tornado"].get_logs()
                  if type(e).__name__ == "Withdrawal" and e.nullifierHash == nullifier), None)
    if match is None:
        return None
    return {"to": match.to, "fee": match.fee, "nullifier": deposit["nullifierHex"]}


@click.group()
@click.option("-r", "--rpc", default=None, help="The RPC the CLI should interact with")
@click.option("-R", "--relayer", default=None, help="Withdraw via relayer")
@click.option("-q", "--quiet", is_flag=True, default=False, help="Quiet mode")
@curve_option
@click.pass_context
def cli(ctx, rpc, relayer, quiet, curve):
    """tornadopy v2 CLI (educational Tornado Cash re-implementation; not audited,
    do not use with real funds).

    The default commands run v2 on the selected curve. The original BN254/Pedersen
    client is under `tornado-cli legacy`.
    """
    ctx.obj = {"rpc": rpc, "relayer": relayer, "quiet": quiet, "curve": get_curve(curve).id}


@cli.command()
@click.argument("currency")
@click.argument("amount")
@click.pass_context
def deposit(ctx, currency, amount):
    """Submit a deposit of CURRENCY (eth or an ERC20 address) and AMOUNT; prints the note."""
    currency = currency.lower()
    state = initialize(ctx.obj["rpc"], ctx.obj["curve"], currency, amount)
    do_deposit(state, currency, amount, quiet=ctx.obj["quiet"])


@cli.command()
@click.argument("note")
@click.argument("recipient")
@click.argument("eth_purchase", required=False, default="0")
@click.pass_context
def withdraw(ctx, note, recipient, eth_purchase):
    """Withdraw a NOTE to RECIPIENT (optionally buying ETH_purchase ETH for gas)."""
    parsed = _parse(note, ctx.obj["curve"])
    state = initialize(ctx.obj["rpc"], parsed["curve"], parsed["currency"], parsed["amount"],
                       note_net_id=parsed["netId"])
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
    if ctx.obj["rpc"] or os.getenv("RPC_URL"):
        boa.set_network_env(ctx.obj["rpc"] or os.getenv("RPC_URL"))
    print_eth_balance(address, "")
    if token_address:
        print_erc20_balance(_erc20_at(token_address), address, f"ERC20 token at {token_address}")


@cli.command()
@click.argument("note")
@click.pass_context
def compliance(ctx, note):
    """Show the deposit and withdrawal of NOTE (proof of asset origin)."""
    parsed = _parse(note, ctx.obj["curve"])
    currency, amount = parsed["currency"], parsed["amount"]
    state = initialize(ctx.obj["rpc"], parsed["curve"], currency, amount, note_net_id=parsed["netId"])
    deposit = parsed["deposit"]

    info = load_deposit_data(state, deposit)
    click.echo("\n=============Deposit=================")
    click.echo(f"Deposit     : {amount} {currency} ({parsed['curve']})")
    click.echo(f"Timestamp   : {info['timestamp']}")
    click.echo(f"Leaf index  : {info['leafIndex']}")
    click.echo(f"Commitment  : {info['commitment']}")
    click.echo(f"Spent       : {info['isSpent']}")

    wd = load_withdrawal_data(state, deposit)
    click.echo("\n=============Withdrawal==============")
    if wd is None:
        click.echo("Withdrawal  : not found")
        return
    click.echo(f"Relayer Fee : {wd['fee']}")
    click.echo(f"To          : {wd['to']}")
    click.echo(f"Nullifier   : {wd['nullifier']}")


@cli.command()
@click.option("-f", "--force", is_flag=True, help="Regenerate even if up-to-date artifacts exist.")
@click.pass_context
def setup(ctx, force):
    """Run the single-party Groth16 setup for the selected curve (same as `tornado-setup`)."""
    curve = ctx.obj["curve"]
    if trusted_setup.is_set_up(curve) and not force:
        click.echo(f"{curve}: up to date in {trusted_setup.show_path(trusted_setup.setup_dir(curve))} (use --force to regenerate)")
    else:
        trusted_setup.run_setup(curve)
    click.echo(f"NOTE: {trusted_setup.SETUP_NOTICE}")


@cli.command()
@click.pass_context
def test(ctx):
    """Automated ETH deposit-withdraw round trip on a fresh in-process boa stack."""
    curve = ctx.obj["curve"]
    quiet = ctx.obj["quiet"]
    click.echo(f"Start performing ETH deposit-withdraw test ({curve})")
    boa.env.set_balance(boa.env.eoa, 10**20)
    hasher = stack.deploy_hasher(curve)
    verifier = stack.deploy_verifier(curve, quiet=quiet)
    denomination = from_decimals("0.1", 18)
    tornado = stack.deploy_eth_tornado(verifier, hasher, denomination, curve)

    state = {"net_id": _chain_id(), "is_local": True, "account": boa.env.eoa,
             "tornado": tornado, "erc20": None, "curve": curve}
    note = do_deposit(state, "eth", "0.1", quiet=quiet)
    parsed = _parse(note, curve)
    recipient = boa.env.generate_address()
    do_withdraw(state, parsed["deposit"], "eth", "0.1", str(recipient), quiet=quiet)
    click.echo(f"Recipient {recipient} balance: {to_decimals(boa.env.get_balance(recipient), 18)} ETH")


def _register_legacy():
    from .legacy.cli import cli as legacy_cli
    cli.add_command(legacy_cli, name="legacy")


_register_legacy()


def main():
    cli()


if __name__ == "__main__":
    main()
