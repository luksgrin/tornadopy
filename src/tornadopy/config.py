"""v2 network configuration: your deployed instances, per network and per curve.

There are no canonical v2 deployments: every instance is one you deployed yourself
(``script/deploy.py``), with a verifier from your own ``tornado-setup``. Addresses are
kept in ``deployments.json`` at the repo root (or ``$TORNADO_DEPLOYMENTS``)::

    {
      "netId<chainId>": {
        "<curve>": {
          "MiMCSponge": "0x...",
          "Verifier": "0x...",
          "eth": {"instanceAddress": {"0.1": "0x...", "1": "0x..."}, "symbol": "ETH", "decimals": 18},
          "<erc20 address>": {"instanceAddress": {"1": "0x..."}, "tokenAddress": "0x...", "decimals": 18}
        }
      }
    }

``script/deploy.py`` writes its entry there when it deploys to a live network. The
original mainnet pools are BN254-only and live in :mod:`tornadopy.legacy.config`.
"""
import json
import os
from pathlib import Path

from .curves import get_curve
from .paths import REPO


def deployments_file() -> Path:
    return Path(os.getenv("TORNADO_DEPLOYMENTS", REPO / "deployments.json"))


def load_deployments() -> dict:
    path = deployments_file()
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        print(f"Error reading or parsing {path}: {exc}")
        return {}


def get_config(net_id, curve) -> dict:
    """The deployment config of ``curve`` on network ``net_id`` (``{}`` if none)."""
    return load_deployments().get(f"netId{net_id}", {}).get(get_curve(curve).id, {})


def record_deployment(net_id, curve, entry: dict) -> Path:
    """Merge ``entry`` into ``deployments.json`` under ``netId<net_id>`` / ``curve``."""
    data = load_deployments()
    slot = data.setdefault(f"netId{net_id}", {}).setdefault(get_curve(curve).id, {})
    for key, value in entry.items():
        if isinstance(value, dict) and isinstance(slot.get(key), dict):
            merged = {**slot[key], **value}
            if "instanceAddress" in value and "instanceAddress" in slot[key]:
                merged["instanceAddress"] = {**slot[key]["instanceAddress"], **value["instanceAddress"]}
            slot[key] = merged
        else:
            slot[key] = value
    path = deployments_file()
    path.write_text(json.dumps(data, indent=2) + "\n")
    return path
