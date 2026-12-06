"""Curve registry for tornadopy v2.

v2 makes the pairing curve a parameter. Everything the hash layer needs from a
curve is its *scalar field* Fr (the field the Groth16 circuit, and therefore
MiMCSponge, the note commitments and the Merkle tree, live in).

Adding a curve means adding one ``Curve`` entry to ``CURVES`` and regenerating
the derived artifacts (circom constants, on-chain hasher bytecode) with::

    uv run python script/gen_v2_artifacts.py
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Curve:
    id: str              # public curve id, e.g. "bls12-381"
    scalar_field: int    # r, the order of the prime-order subgroup = circuit field
    circom_prime: str    # value for `circom --prime ...`

    @property
    def slug(self) -> str:
        """Filesystem/identifier friendly id ("bls12-381" -> "bls12_381")."""
        return self.id.replace("-", "_")


BN254 = Curve(
    id="bn254",
    scalar_field=21888242871839275222246405745257275088548364400416034343698204186575808495617,
    circom_prime="bn128",
)

BLS12_381 = Curve(
    id="bls12-381",
    scalar_field=0x73EDA753299D7D483339D80809A1D80553BDA402FFFE5BFEFFFFFFFF00000001,
    circom_prime="bls12381",
)

CURVES: dict[str, Curve] = {c.id: c for c in (BN254, BLS12_381)}

#: v2 default. BN254 stays selectable (and is what the legacy v1 stack uses).
DEFAULT_CURVE = BLS12_381.id
LEGACY_CURVE = BN254.id


def get_curve(curve: "str | Curve") -> Curve:
    """Resolve a curve id (or pass a ``Curve`` through)."""
    if isinstance(curve, Curve):
        return curve
    try:
        return CURVES[curve]
    except KeyError:
        raise ValueError(
            f"unknown curve {curve!r}; registered curves: {sorted(CURVES)}"
        ) from None


def field_modulus(curve: "str | Curve") -> int:
    """Scalar field modulus r of ``curve``."""
    return get_curve(curve).scalar_field
