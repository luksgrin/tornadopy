"""tornadopy: an educational Python + Vyper re-implementation of Tornado Cash.

Not audited; do not use with real funds.

The default code path is v2: MiMCSponge-only notes and tree over the scalar field of a
selectable pairing curve (``"bls12-381"`` by default, ``"bn254"`` selectable), Groth16
via groth16py, and per-user single-party setups (``tornado-setup``). The original
BN254 / Pedersen flow lives, quarantined, in :mod:`tornadopy.legacy`.
"""

__version__ = "0.2.0"
