"""MiMCSponge over the scalar field of a registered curve.

This is circomlib's ``MiMCSponge`` construction, generalised from BN254 to any
field in :mod:`tornadopy.curves`:

* the permutation is a 2-branch Feistel network with ``NROUNDS = 220`` rounds,
  round function ``F(x) = (x + k + c_i)^5`` over Fr;
* the round constants are the keccak256 chain seeded with ``"mimcsponge"``
  (``c_i = keccak^(i+1)("mimcsponge") mod r``), with ``c_0 = c_219 = 0``;
* the sponge absorbs one field element per permutation into the left branch
  (rate 1, capacity 1) and squeezes outputs from the left branch.

``k`` is the MiMC key. Tornado always uses ``k = 0`` (Merkle tree); v2 uses the
key as a domain-separation tag (see :mod:`tornadopy.v2`).

Parameter soundness, checked for every registered field by
:func:`check_parameters` (raised as errors, not ``assert``, so ``-O`` keeps them):

1. ``gcd(5, r - 1) == 1``. Then ``x -> x^5`` is a bijection of Fr (its inverse
   is ``x -> x^(5^-1 mod r-1)``); MiMC's security analysis assumes the round
   function is a permutation. (Both BN254 and BLS12-381 use alpha = 5 in
   Poseidon for the same reason.)
2. Round bound. For the Feistel MiMC-2n/n construction with exponent ``d``
   the designers' bound is ``2 * ceil(log_d(r))`` rounds: after that many
   rounds the algebraic degree ``d^rounds`` exceeds the field size in both
   branches, defeating interpolation / GCD / algebraic-degree attacks. With
   ``d = 5`` this is ``2 * m`` where ``m`` is the least integer with
   ``5^m >= r``. Both BN254 (r ~ 2^253.6) and BLS12-381 (r ~ 2^254.9) give
   ``m = 110``, i.e. exactly 220 rounds, which is what circomlib uses. A field
   needing more than 220 rounds is rejected rather than silently weakened.
"""
from functools import lru_cache
from math import gcd

from eth_utils import keccak

from .curves import Curve, DEFAULT_CURVE, get_curve

NROUNDS = 220
EXPONENT = 5
SEED = "mimcsponge"


def required_rounds(r: int, d: int = EXPONENT) -> int:
    """Feistel-MiMC round bound ``2 * ceil(log_d(r))`` (exact integer arithmetic)."""
    m, acc = 0, 1
    while acc < r:
        acc *= d
        m += 1
    return 2 * m


def check_parameters(curve: "str | Curve") -> None:
    """Raise ``ValueError`` if MiMCSponge(220, x^5) is unsound over ``curve``'s Fr."""
    c = get_curve(curve)
    r = c.scalar_field
    if gcd(EXPONENT, r - 1) != 1:
        raise ValueError(f"{c.id}: x^{EXPONENT} is not a permutation of Fr (gcd(5, r-1) != 1)")
    need = required_rounds(r)
    if NROUNDS < need:
        raise ValueError(f"{c.id}: MiMC needs {need} rounds over a {r.bit_length()}-bit field, have {NROUNDS}")


def raw_round_constants() -> list[bytes]:
    """The unreduced 32-byte keccak chain ``keccak^(i+1)(SEED)`` for rounds 1..218.

    Index ``i`` holds the constant of round ``i``; entries 0 and 219 are ``None``
    (those rounds use the constant 0). Field independent: reduce mod r to use.
    """
    out: list = [None] * NROUNDS
    h = keccak(text=SEED)
    for i in range(1, NROUNDS - 1):
        h = keccak(h)
        out[i] = h
    return out


@lru_cache(maxsize=None)
def round_constants(curve: "str | Curve" = DEFAULT_CURVE) -> tuple[int, ...]:
    """The 220 MiMCSponge round constants reduced mod r (``c_0 = c_219 = 0``)."""
    c = get_curve(curve)
    check_parameters(c)
    r = c.scalar_field
    return tuple(0 if h is None else int.from_bytes(h, "big") % r for h in raw_round_constants())


def mimc_feistel(xL: int, xR: int, k: int = 0, curve: "str | Curve" = DEFAULT_CURVE) -> tuple[int, int]:
    """One MiMC Feistel permutation (circomlib ``MiMCFeistel``) over ``curve``'s Fr."""
    p = get_curve(curve).scalar_field
    cts = round_constants(curve)
    xL, xR, k = xL % p, xR % p, k % p
    for i in range(NROUNDS):
        t5 = pow((k + xL + cts[i]) % p, EXPONENT, p)
        if i < NROUNDS - 1:
            xL, xR = (xR + t5) % p, xL
        else:
            xR = (xR + t5) % p
    return xL, xR


def mimc_sponge(inputs, k: int = 0, n_outputs: int = 1, curve: "str | Curve" = DEFAULT_CURVE) -> list[int]:
    """circomlib ``MiMCSponge(nInputs, 220, nOutputs)`` with key ``k``.

    Absorbs each input into the left branch (starting from state (0, 0)),
    permuting after each, then squeezes ``n_outputs`` left-branch values.
    """
    p = get_curve(curve).scalar_field
    inputs = list(inputs)
    if not inputs:
        raise ValueError("mimc_sponge needs at least one input")
    for x in inputs:
        if not 0 <= x < p:
            raise ValueError("inputs must be inside the field")
    xL, xR = 0, 0
    for x in inputs:
        xL, xR = mimc_feistel((xL + x) % p, xR, k, curve)
    outs = [xL]
    for _ in range(n_outputs - 1):
        xL, xR = mimc_feistel(xL, xR, k, curve)
        outs.append(xL)
    return outs


def hash_left_right(left: int, right: int, curve: "str | Curve" = DEFAULT_CURVE) -> int:
    """Merkle node hash: MiMCSponge(left, right), k = 0.

    Mirrors ``MerkleTreeWithHistory.hashLeftRight`` (two calls to the on-chain
    ``MiMCSponge(xL, xR)`` with an addmod of ``right`` in between).
    """
    return mimc_sponge((left, right), k=0, curve=curve)[0]


@lru_cache(maxsize=None)
def zero_value(curve: "str | Curve" = DEFAULT_CURVE) -> int:
    """Merkle zero leaf: ``keccak256("tornado") mod r``."""
    return int.from_bytes(keccak(text="tornado"), "big") % get_curve(curve).scalar_field


def zeros(levels: int, curve: "str | Curve" = DEFAULT_CURVE) -> list[int]:
    """Zero subtree roots ``[z_0, ..., z_levels]`` with ``z_{i+1} = H(z_i, z_i)``."""
    z = [zero_value(curve)]
    for _ in range(levels):
        z.append(hash_left_right(z[-1], z[-1], curve))
    return z
