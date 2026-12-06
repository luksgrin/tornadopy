"""LEGACY Tornado Cash CLI (BN254 / Pedersen): ``tornado-cli legacy ...``.

The original client, kept only to interact with the original Tornado Cash pools (for
example the real mainnet instances). Every command prints a warning first: BN254 should
be treated as insecure (Ethereum Foundation advisory, 2026-12-06). The default commands
of ``tornado-cli`` are the v2 flow.
"""
import json
import os

import boa
import click
import requests
from dotenv import load_dotenv
from eth_account import Account
from eth_utils import to_checksum_address

from ..note import NoteError
from ..paths import INTERFACES, LEGACY_CONTRACTS
from ..utils import (
    from_decimals,
    print_erc20_balance,
    print_eth_balance,
    to_decimals,
)
from . import EXTRA_HINT, has_extra, warn
from .config import get_config
from .crypto import create_deposit
from .note import build_note, parse_note
from .proof import fetch_deposit_leaves, generate_proof

load_dotenv()

_CONTRACTS = LEGACY_CONTRACTS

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


def _chain_id():
    try:
        return boa.env.get_chain_id()          # NetworkEnv (live RPC)
    except AttributeError:
        return boa.env.evm.patch.chain_id      # in-process pyevm


def _tornado_at(address, currency):
    """Bind a deployed Tornado instance to its Vyper ABI at `address`."""
    src = "LegacyETHTornado.vy" if currency == "eth" else "LegacyERC20Tornado.vy"
    return boa.load_partial(str(_CONTRACTS / src)).at(to_checksum_address(address))


def _erc20_at(address):
    return boa.loads_abi(json.dumps(_ERC20_ABI), name="ERC20").at(to_checksum_address(address))


def initialize(rpc, currency, amount, note_net_id=None):
    """Set up the boa env and resolve the Tornado (and optional ERC20) contracts."""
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

    config = get_config(net_id)
    key = "eth" if currency == "eth" else currency
    try:
        tornado_address = config[key]["instanceAddress"][amount]
    except (KeyError, TypeError):
        raise click.ClickException(
            "There is no such tornado instance, check the currency and amount you provide"
        )

    tornado = _tornado_at(tornado_address, currency)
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
    }


def do_deposit(ctx, currency, amount, quiet=False):
    """Create a note and submit a deposit; returns the note string."""
    deposit = create_deposit()
    note = build_note(currency, amount, ctx["net_id"], deposit["preimage"])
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
        base_amount = int(amount)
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


def do_withdraw(ctx, deposit, currency, amount, recipient, relayer_url=None, refund="0", quiet=False):
    """Withdraw a note to `recipient`, directly or through a relayer."""
    if currency == "eth" and refund != "0":
        raise click.ClickException("The ETH refund is supposed to be 0 for ETH withdrawals")
    refund_wei = from_decimals(refund, 18)
    recipient = to_checksum_address(recipient)
    tornado = ctx["tornado"]

    if relayer_url:
        if relayer_url.endswith(".eth"):
            raise click.ClickException("ENS resolving is not supported; provide the relayer DNS name")
        status = requests.get(relayer_url + "/status").json()
        relayer_address = status["relayerAddress"]
        click.echo(f"Relay address: {relayer_address}")
        proof_data = generate_proof(
            tornado, deposit, recipient, relayer=relayer_address, refund=refund_wei, quiet=quiet
        )
        click.echo("Sending withdraw transaction through relay")
        resp = requests.post(
            relayer_url + "/relay",
            json={"contract": tornado.address, "proof": proof_data["proof"], "args": proof_data["args"]},
        ).json()
        click.echo(f"Relayer response: {resp}")
    else:
        # On a live instance, rebuild the tree from all Deposit events (eth_getLogs);
        # in-process the single-deposit fallback in generate_proof suffices.
        leaves = fetch_deposit_leaves(ctx["rpc"], tornado.address) if ctx.get("rpc") else None
        proof_data = generate_proof(tornado, deposit, recipient, refund=refund_wei,
                                    leaves=leaves, quiet=quiet)
        if not quiet:
            click.echo("Submitting withdraw transaction")
        proof, args = proof_data["proof"], proof_data["args"]
        tornado.withdraw(
            bytes.fromhex(proof[2:]),
            bytes.fromhex(args[0][2:]),
            bytes.fromhex(args[1][2:]),
            to_checksum_address(args[2]),
            to_checksum_address(args[3]),
            int(args[4], 16),
            int(args[5], 16),
            value=refund_wei,
        )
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


def _parse(note):
    try:
        return parse_note(note)
    except NoteError as exc:
        raise click.ClickException(str(exc)) from None


@click.group()
@click.option("-r", "--rpc", default=None, help="The RPC the CLI should interact with")
@click.option("-R", "--relayer", default=None, help="Withdraw via relayer")
@click.option("-q", "--quiet", is_flag=True, default=False, help="Quiet mode")
@click.pass_context
def cli(ctx, rpc, relayer, quiet):
    """LEGACY BN254/Pedersen flow, for the original Tornado Cash pools only.

    BN254 should be treated as insecure (Ethereum Foundation advisory, 2026-12-06).
    Needs the optional `legacy` extra (pedersenpy).
    """
    warn()
    if not has_extra() and ctx.invoked_subcommand not in ("balance", "download"):
        raise click.ClickException(EXTRA_HINT)
    parent = dict(ctx.obj or {})
    ctx.obj = {
        "rpc": rpc if rpc is not None else parent.get("rpc"),
        "relayer": relayer if relayer is not None else parent.get("relayer"),
        "quiet": quiet or parent.get("quiet", False),
    }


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
    parsed = _parse(note)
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
    parsed = _parse(note)
    currency, amount = parsed["currency"], parsed["amount"]
    state = initialize(ctx.obj["rpc"], currency, amount, note_net_id=parsed["netId"])
    deposit = parsed["deposit"]

    info = load_deposit_data(state, deposit)
    click.echo("\n=============Deposit=================")
    click.echo(f"Deposit     : {amount} {currency}")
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
@click.pass_context
def test(ctx):
    """Automated legacy ETH deposit-withdraw round trip on a fresh in-process boa stack."""
    from ..runtime_bytecode import RuntimeBytecodeHandler

    click.echo("Start performing ETH deposit-withdraw test")
    boa.env.set_balance(boa.env.eoa, 10**20)
    hasher = RuntimeBytecodeHandler(
        str(_CONTRACTS / "MiMCSponge_bytecode.json"),
        interface_path=str(INTERFACES / "IHasher.vyi"),
    ).deploy()
    verifier = boa.load(str(_CONTRACTS / "LegacyVerifier.vy"))
    denomination = from_decimals("0.1", 18)
    tornado = boa.load(str(_CONTRACTS / "LegacyETHTornado.vy"), verifier.address, hasher.address, denomination, 20)

    state = {"net_id": _chain_id(), "is_local": True, "account": boa.env.eoa,
             "tornado": tornado, "erc20": None}
    note = do_deposit(state, "eth", "0.1", quiet=ctx.obj["quiet"])
    parsed = _parse(note)
    recipient = boa.env.generate_address()
    do_withdraw(state, parsed["deposit"], "eth", "0.1", str(recipient), quiet=ctx.obj["quiet"])
    click.echo(f"Recipient {recipient} balance: {to_decimals(boa.env.get_balance(recipient), 18)} ETH")


@cli.command()
def download():
    """Re-fetch the original circuit and keys into build/circuits/legacy."""
    from .download import main as download_main
    download_main()
