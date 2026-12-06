"""Deploy a v2 Tornado set: MiMCSponge hasher, Groth16 verifier, ETH (and ERC20) instances.

The curve comes from ``TORNADO_CURVE`` (default ``bls12-381``) or ``--curve`` when run
directly. If no up-to-date setup exists for that curve, the single-party setup runs first
(``tornado-setup``; education and testing only) and its emitted ``Verifier.vy`` is the
verifier that gets deployed.

    uv run mox run deploy                                  # in-process pyevm, bls12-381
    TORNADO_CURVE=bn254 uv run mox run deploy              # same, on bn254
    uv run mox run deploy --network <name>                 # a configured network
    uv run python script/deploy.py --curve bn254           # without moccasin (in-process)

On a live network the addresses are recorded in ``deployments.json`` under
``netId<chainId>`` / ``<curve>``, where ``tornado-cli`` finds them. The BLS12-381
verifier needs the EIP-2537 precompiles (Prague / Pectra).
"""
import argparse
import os

import boa

from tornadopy import config, stack, trusted_setup
from tornadopy.curves import CURVES, DEFAULT_CURVE, get_curve

ETH_DENOMINATIONS = ["0.1", "1", "10", "100"]          # ETH
ERC20_DENOMINATIONS = ["1", "10", "100", "1000"]      # tokens (18 decimals)


def _wei(amount: str, decimals: int = 18) -> int:
    from tornadopy.utils import from_decimals
    return from_decimals(amount, decimals)


def deploy(erc20_token=None, curve=None, eth_denominations=ETH_DENOMINATIONS,
           erc20_denominations=ERC20_DENOMINATIONS):
    """Deploy the v2 set on ``curve`` (default: ``TORNADO_CURVE`` or bls12-381).

    `erc20_token`: address of an ERC20 to deploy ERC20 Tornado instances against; if None,
    only the ETH instances are deployed. Returns a dict of deployed contracts.
    """
    curve = get_curve(curve or os.getenv("TORNADO_CURVE") or DEFAULT_CURVE).id
    print(f"Deploying the tornadopy v2 set on {curve} "
          "(educational, not audited; do not use with real funds)")
    trusted_setup.ensure_setup(curve)
    deployed = {"curve": curve}

    hasher = stack.deploy_hasher(curve)
    print(f"MiMCSponge ({curve}) deployed at: {hasher.address}")
    deployed["MiMCSponge"] = hasher

    verifier = stack.deploy_verifier(curve)
    print(f"Verifier ({curve}) deployed at: {verifier.address}")
    deployed["Verifier"] = verifier

    for amount in eth_denominations:
        t = stack.deploy_eth_tornado(verifier, hasher, _wei(amount), curve)
        print(f"ETHTornado of {amount} ETH deployed at: {t.address}")
        deployed[f"{amount}ETHTornado"] = t

    if erc20_token is not None:
        for amount in erc20_denominations:
            t = stack.deploy_erc20_tornado(verifier, hasher, _wei(amount), erc20_token, curve)
            print(f"ERC20Tornado of {amount} tokens deployed at: {t.address}")
            deployed[f"{amount}ERC20Tornado"] = t
    return deployed


def deployment_entry(deployed, erc20_token=None) -> dict:
    """The ``deployments.json`` entry (see :mod:`tornadopy.config`) for ``deploy()``'s result."""
    entry = {
        "MiMCSponge": str(deployed["MiMCSponge"].address),
        "Verifier": str(deployed["Verifier"].address),
        "eth": {"instanceAddress": {}, "symbol": "ETH", "decimals": 18},
    }
    for name, c in deployed.items():
        if name.endswith("ETHTornado"):
            entry["eth"]["instanceAddress"][name[: -len("ETHTornado")]] = str(c.address)
    if erc20_token is not None:
        token = str(erc20_token).lower()
        entry[token] = {"instanceAddress": {}, "tokenAddress": str(erc20_token), "decimals": 18}
        for name, c in deployed.items():
            if name.endswith("ERC20Tornado"):
                entry[token]["instanceAddress"][name[: -len("ERC20Tornado")]] = str(c.address)
    return entry


def _is_live_network() -> bool:
    return hasattr(boa.env, "get_chain_id")  # NetworkEnv; the in-process pyevm has no RPC


def _record(deployed, erc20_token=None):
    if _is_live_network():
        path = config.record_deployment(boa.env.get_chain_id(), deployed["curve"],
                                        deployment_entry(deployed, erc20_token))
        print(f"Recorded the addresses in {path}")


def moccasin_main():
    erc20 = os.getenv("TORNADO_ERC20_TOKEN") or None
    deployed = deploy(erc20_token=erc20)
    _record(deployed, erc20)
    return deployed


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Deploy a v2 Tornado set in-process (pyevm).")
    ap.add_argument("--curve", choices=sorted(CURVES), default=os.getenv("TORNADO_CURVE") or DEFAULT_CURVE)
    args = ap.parse_args()
    boa.env.set_balance(boa.env.eoa, 10**21)
    deploy(curve=args.curve)
