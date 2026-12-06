"""LEGACY cryptographic primitives of the original Tornado Cash (BN254), ported from circomlib.

Only used by the legacy flow (:mod:`tornadopy.legacy`). ``pedersenpy`` is an optional
dependency (the ``legacy`` extra) and is imported on first use.

This module contains the two hash functions Tornado relies on:

* ``pedersen_hash`` — used for note commitments and nullifier hashes. Backed by
  ``pedersenpy`` (circomlibjs-compatible) with a babyJubjub point unpack so the
  result is the x-coordinate the circuits/contracts expect.
* ``mimc_sponge`` / ``hash_left_right`` — the MiMCSponge hash used by the deposit
  Merkle tree. Verified byte-for-byte against ``MerkleTreeWithHistory.zeros()``.
"""
import os

from .. import mimc as _mimc
from ..curves import LEGACY_CURVE

# BN254 scalar field, shared by babyJubjub and MiMCSponge.
FIELD_PRIME = 21888242871839275222246405745257275088548364400416034343698204186575808495617

# keccak256("tornado") % FIELD_PRIME — the Merkle tree's zero leaf value.
ZERO_VALUE = 21663839004416932945382355908790599225266501822907911457504978515578255421292

# --------------------------------------------------------------------------- #
# Pedersen hash (note commitments / nullifier hashes)
# --------------------------------------------------------------------------- #

# BabyJubjub curve parameters (twisted Edwards form): A*x^2 + y^2 = 1 + D*x^2*y^2
CURVE_A = 168700
CURVE_D = 168696

# circomlib packs a point as the 32-byte little-endian y coordinate, with the
# most significant bit flagging whether x is "negative" (x > (p-1)/2).
_HALF_PRIME = (FIELD_PRIME - 1) // 2

_pedersen = None


def _pedersen_hasher():
    """The circomlib Pedersen hasher, imported lazily from the optional ``pedersenpy``."""
    global _pedersen
    if _pedersen is None:
        try:
            from pedersenpy import CircomPedersen
        except ImportError as exc:
            from . import EXTRA_HINT
            raise ImportError(EXTRA_HINT) from exc
        _pedersen = CircomPedersen()
    return _pedersen


def _modular_sqrt(a, p):
    """Tonelli-Shanks square root of `a` modulo prime `p` (p has high 2-adicity)."""
    a %= p
    if a == 0:
        return 0
    if pow(a, (p - 1) // 2, p) != 1:
        raise ValueError("no modular square root exists")

    q, s = p - 1, 0
    while q % 2 == 0:
        q //= 2
        s += 1

    z = 2
    while pow(z, (p - 1) // 2, p) != p - 1:
        z += 1

    m, c, t, r = s, pow(z, q, p), pow(a, q, p), pow(a, (q + 1) // 2, p)
    while t != 1:
        i, t2i = 0, t
        while t2i != 1:
            t2i = (t2i * t2i) % p
            i += 1
        b = pow(c, 1 << (m - i - 1), p)
        m, c = i, (b * b) % p
        t = (t * c) % p
        r = (r * b) % p
    return r


def _unpack_point(packed):
    """Recover the babyJub point (x, y) from its circomlib packed encoding."""
    buff = bytearray(packed)
    sign = bool(buff[31] & 0x80)
    buff[31] &= 0x7F
    y = int.from_bytes(buff, "little")

    y2 = (y * y) % FIELD_PRIME
    num = (1 - y2) % FIELD_PRIME
    den = (CURVE_A - CURVE_D * y2) % FIELD_PRIME
    x2 = (num * pow(den, -1, FIELD_PRIME)) % FIELD_PRIME

    x = _modular_sqrt(x2, FIELD_PRIME)
    if (x > _HALF_PRIME) != sign:
        x = (FIELD_PRIME - x) % FIELD_PRIME
    return x, y


def pedersen_hash(data):
    """Tornado-compatible Pedersen hash: the x-coordinate of the babyJub point.

    Matches circomlib's ``babyJub.unpackPoint(pedersenHash.hash(data))[0]``.
    """
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("pedersen_hash expects raw bytes")
    packed = _pedersen_hasher().hash(bytes(data))
    x, _ = _unpack_point(packed)
    return x


# --------------------------------------------------------------------------- #
# MiMCSponge hash (deposit Merkle tree)
# --------------------------------------------------------------------------- #

# The generic, curve-parameterised implementation lives in ``tornadopy.mimc``;
# these legacy entry points pin it to BN254 and keep their original outputs.
_MIMC_NROUNDS = _mimc.NROUNDS


def _mimc_constants():
    """Round constants: keccak chain seeded with "mimcsponge" (circomlib)."""
    return list(_mimc.round_constants(LEGACY_CURVE))


_MIMC_CTS = _mimc_constants()


def _mimc_feistel(xL, xR, k):
    """One MiMCSponge Feistel permutation (circomlib mimcsponge.hash)."""
    return _mimc.mimc_feistel(xL, xR, k, LEGACY_CURVE)


def mimc_sponge(in_xL, in_xR):
    """Mirror of the on-chain ``IHasher.MiMCSponge(xL, xR)`` (key = 0)."""
    return _mimc_feistel(in_xL % FIELD_PRIME, in_xR % FIELD_PRIME, 0)


def hash_left_right(left, right):
    """MiMC hash of two tree nodes — mirrors ``MerkleTreeWithHistory.hashLeftRight``."""
    p = FIELD_PRIME
    if not (left < p and right < p):
        raise ValueError("inputs must be inside the field")
    R, C = mimc_sponge(left, 0)
    R = (R + right) % p
    R, _ = mimc_sponge(R, C)
    return R


# --------------------------------------------------------------------------- #
# Deposits
# --------------------------------------------------------------------------- #

def _rbytes_int(nbytes=31):
    """Random little-endian bigint of `nbytes` bytes (circomlib rbigint)."""
    return int.from_bytes(os.urandom(nbytes), "little")


def create_deposit(nullifier=None, secret=None):
    """Build a deposit object from a nullifier/secret pair (random if omitted).

    Mirrors cli.js ``createDeposit``. The note string is assembled by the caller
    (it needs the currency/amount/netId context), so it is not included here.
    """
    if nullifier is None:
        nullifier = _rbytes_int(31)
    if secret is None:
        secret = _rbytes_int(31)

    preimage = nullifier.to_bytes(31, "little") + secret.to_bytes(31, "little")
    commitment = pedersen_hash(preimage)
    nullifier_hash = pedersen_hash(nullifier.to_bytes(31, "little"))

    return {
        "nullifier": nullifier,
        "secret": secret,
        "preimage": preimage,
        "commitment": commitment,
        "commitmentHex": "0x" + format(commitment, "064x"),
        "nullifierHash": nullifier_hash,
        "nullifierHex": "0x" + format(nullifier_hash, "064x"),
    }
