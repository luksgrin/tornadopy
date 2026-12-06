"""Minimal standalone deposit + withdraw demo, fully in-process via boa.

Run ``tornado-demo`` (v2, BLS12-381 by default; ``--curve bn254`` or ``TORNADO_CURVE``
to change the curve). It runs the single-party setup if needed, deploys a fresh ETH
Tornado stack (MiMCSponge hasher, the emitted Groth16 verifier, ETHTornado), deposits one
note, then withdraws it to a fresh recipient. No chain needed.

``tornado-demo --legacy`` runs the original BN254 / Pedersen demo instead (needs the
``legacy`` extra).
"""
import boa
import click

from . import stack, trusted_setup
from .curves import CURVES, DEFAULT_CURVE, get_curve
from .note import build_note, parse_note
from .proof import ProofError, generate_proof, withdraw_args
from .utils import from_decimals, to_decimals
from .v2 import create_deposit

AMOUNT = "0.1"


def run(curve=DEFAULT_CURVE, quiet=False) -> dict:
    """Deploy, deposit and withdraw once on ``curve``; returns the note, recipient and gas."""
    curve = get_curve(curve).id
    trusted_setup.ensure_setup(curve, quiet=quiet)
    boa.env.set_balance(boa.env.eoa, 10**20)
    hasher = stack.deploy_hasher(curve)
    verifier = stack.deploy_verifier(curve, quiet=quiet)
    denomination = from_decimals(AMOUNT, 18)
    tornado = stack.deploy_eth_tornado(verifier, hasher, denomination, curve)
    net_id = boa.env.evm.patch.chain_id

    # Deposit
    deposit = create_deposit(curve=curve)
    note = build_note(curve, "eth", AMOUNT, net_id, deposit["preimage"])
    print("Sending deposit transaction...")
    tornado.deposit(deposit["commitment"].to_bytes(32, "big"), value=denomination)
    deposit_gas = tornado._computation.get_gas_used()
    print(f"Deposited note: {note}")

    # Withdraw (from the note string alone, as a user would)
    parsed = parse_note(note, curve=curve)
    recipient = boa.env.generate_address()
    proof_data = generate_proof(tornado, parsed["deposit"], recipient, quiet=quiet)
    print("Sending withdrawal transaction...")
    tornado.withdraw(*withdraw_args(proof_data))
    withdraw_gas = tornado._computation.get_gas_used()
    received = boa.env.get_balance(recipient)
    print(f"Done: recipient {recipient} received {to_decimals(received, 18)} ETH")
    print(f"Gas (execution, excluding the 21000 base and calldata): deposit {deposit_gas:,}, "
          f"withdraw {withdraw_gas:,}; proof {len(proof_data['proof']) // 2 - 1} bytes")
    return {"note": note, "recipient": recipient, "received": received,
            "deposit_gas": deposit_gas, "withdraw_gas": withdraw_gas}


@click.command()
@click.option("-c", "--curve", type=click.Choice(sorted(CURVES)), envvar="TORNADO_CURVE",
              default=DEFAULT_CURVE, show_default=True, help="Pairing curve (env: TORNADO_CURVE).")
@click.option("--legacy", is_flag=True,
              help="Run the original BN254/Pedersen demo instead (insecure curve; needs the legacy extra).")
def main(curve, legacy):
    """Deposit and withdraw one note on a fresh in-process stack (educational; not audited)."""
    if legacy:
        from .legacy import EXTRA_HINT, has_extra
        from .legacy.demo import main as legacy_main

        if not has_extra():
            raise click.ClickException(EXTRA_HINT)
        legacy_main()
        return
    print(f"tornadopy v2 demo on {curve} (educational, not audited; do not use with real funds)")
    try:
        run(curve)
    except ProofError as exc:
        raise click.ClickException(str(exc)) from None


if __name__ == "__main__":
    main()
