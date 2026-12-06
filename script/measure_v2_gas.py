"""Measure gas of the v2 hashers / Merkle tree against the legacy BN254 stack (titanoboa).

Numbers are execution gas measured inside the call with ``msg.gas`` (no 21000
intrinsic cost, no calldata cost).
``hashLeftRight`` is reported with the hasher address already warm (a real
transaction pays an extra 2,500 for the first, cold, access to it).

    uv run python script/measure_v2_gas.py
"""
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import boa  # noqa: E402
import boa.interpret  # noqa: E402

from script.runtime_bytecode_handler import RuntimeBytecodeHandler  # noqa: E402
from tornadopy import v2  # noqa: E402
from tornadopy.curves import CURVES  # noqa: E402

IHASHER = str(REPO / "contracts" / "interfaces" / "IHasher.vyi")
LEVELS = 20
N_INSERTS = 4


def _setup():
    os.chdir(REPO)
    boa.interpret.set_search_paths([str(REPO), str(REPO / "contracts")])


def _hasher(path):
    return RuntimeBytecodeHandler(str(path), interface_path=IHASHER).deploy()


def _probe(tree, deploy_gas):
    # Probe twice: boa keeps EIP-2929 warm addresses across calls, so the first
    # probe may or may not pay the cold surcharge depending on history.
    tree.hash_gas((1).to_bytes(32, "big"), (2).to_bytes(32, "big"))
    hash_gas = tree.hash_gas((1).to_bytes(32, "big"), (2).to_bytes(32, "big"))
    first_insert = tree.insert_gas((11).to_bytes(32, "big"))
    later = [tree.insert_gas((12 + i).to_bytes(32, "big")) for i in range(N_INSERTS - 1)]
    return {
        "hashLeftRight": hash_gas,
        "insert (first)": first_insert,
        "insert (typical)": max(later),
        "deploy tree": deploy_gas,
    }


def _deploy(path, *args):
    c = boa.load(str(path), *args)
    return c, c._computation.get_gas_used()


def measure() -> dict[str, dict[str, int]]:
    _setup()
    out = {}
    legacy_hasher = _hasher(REPO / "contracts" / "MiMCSponge_bytecode.json")
    tree, g = _deploy(REPO / "tests" / "contracts" / "MerkleTreeLegacyHarness.vy", legacy_hasher.address, LEVELS)
    out["legacy (bn254)"] = _probe(tree, g)
    for cid, curve in CURVES.items():
        h = _hasher(v2.hasher_bytecode_path(cid))
        tree, g = _deploy(
            REPO / "tests" / "contracts" / "MerkleTreeV2Harness.vy", h.address, LEVELS, curve.scalar_field
        )
        out[f"v2 ({cid})"] = _probe(tree, g)
    return out


def main():
    res = measure()
    rows = list(next(iter(res.values())))
    print(f"{'':18}" + "".join(f"{k:>18}" for k in res))
    for r in rows:
        print(f"{r:18}" + "".join(f"{res[k][r]:>18,}" for k in res))


if __name__ == "__main__":
    main()
