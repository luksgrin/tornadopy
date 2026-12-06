"""Repository paths used by tornadopy (contracts, circuits, build artifacts).

tornadopy runs from a source checkout (``uv sync``): the contracts and circuits are
read from the repository, not from the installed package.

Layout:

* ``contracts/`` and ``circuits/``: the v2 (curve-parameterised) stack;
* ``build/circuits/<curve>/``: per-curve trusted-setup output of ``tornado-setup``
  (proving key, verifying key, emitted ``Verifier.vy``); gitignored. Override the
  root with ``TORNADO_BUILD_DIR``;
* ``contracts/legacy/``, ``circuits/legacy/``, ``build/circuits/legacy/``: the
  original BN254 / Pedersen stack, kept only for the real mainnet pools.
"""
import os
from pathlib import Path

from .curves import DEFAULT_CURVE, get_curve

REPO = Path(__file__).resolve().parents[2]

CONTRACTS = REPO / "contracts"
INTERFACES = CONTRACTS / "interfaces"
CIRCUITS = REPO / "circuits"

LEGACY_CONTRACTS = CONTRACTS / "legacy"
LEGACY_CIRCUITS = CIRCUITS / "legacy"
LEGACY_BUILD = REPO / "build" / "circuits" / "legacy"


def build_root() -> Path:
    """Root of the per-curve setup artifacts (``$TORNADO_BUILD_DIR`` or ``build/circuits``)."""
    return Path(os.getenv("TORNADO_BUILD_DIR", REPO / "build" / "circuits"))


def setup_dir(curve=DEFAULT_CURVE) -> Path:
    """Directory holding ``curve``'s proving key, verifying key and ``Verifier.vy``."""
    return build_root() / get_curve(curve).slug
