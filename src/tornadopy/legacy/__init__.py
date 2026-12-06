"""The original Tornado Cash flow: BN254 Groth16, Pedersen hash on Baby Jubjub.

LEGACY. This is the project as it was before v2 (frozen at the git tag / GitHub
release ``original-bn254-version``). It is kept, quarantined here, only because it is
the only way to talk to the real mainnet Tornado Cash pools (the playground's Part 1
and ``data/tornado_events_1eth.parquet``): it is compatible with the deployed
contracts, proving key and verifier.

BN254 should be treated as insecure (Ethereum Foundation advisory, 2026-12-06). Use
the default (v2) code path for anything else. The Pedersen hash needs the optional
``legacy`` extra (``uv sync --extra legacy`` / ``pip install 'tornadopy[legacy]'``).
"""
import sys

WARNING = (
    "WARNING: legacy BN254/Pedersen flow. BN254 should be treated as insecure "
    "(Ethereum Foundation advisory, 2026-12-06); kept only for the original mainnet "
    "Tornado Cash pools. Educational, not audited: do not use with real funds."
)

_warned = False


def warn(once: bool = True) -> None:
    """Print the one-line legacy warning to stderr (once per process by default)."""
    global _warned
    if once and _warned:
        return
    _warned = True
    print(WARNING, file=sys.stderr)


EXTRA_HINT = (
    "The legacy (BN254/Pedersen) flow needs the optional 'legacy' extra: "
    "run `uv sync --extra legacy` or `pip install 'tornadopy[legacy]'`."
)


def has_extra() -> bool:
    """Whether the optional ``pedersenpy`` dependency (the ``legacy`` extra) is installed."""
    import importlib.util

    return importlib.util.find_spec("pedersenpy") is not None
