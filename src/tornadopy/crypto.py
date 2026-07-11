import os
from eth_utils import to_hex
from pedersenpy import CircomPedersen

# BabyJubjub curve parameters (twisted Edwards form) over the BN254 scalar field.
# Curve equation: A * x^2 + y^2 = 1 + D * x^2 * y^2
FIELD_PRIME = 21888242871839275222246405745257275088548364400416034343698204186575808495617
CURVE_A = 168700
CURVE_D = 168696

# circomlib packs a point as the 32-byte little-endian y coordinate, with the
# most significant bit flagging whether x is "negative" (x > (p-1)/2).
_HALF_PRIME = (FIELD_PRIME - 1) // 2

_pedersen = CircomPedersen()


def _modular_sqrt(a, p):
    """Tonelli-Shanks square root of `a` modulo prime `p` (p has high 2-adicity)."""
    a %= p
    if a == 0:
        return 0
    if pow(a, (p - 1) // 2, p) != 1:
        raise ValueError("no modular square root exists")

    # Factor p - 1 = q * 2^s with q odd.
    q, s = p - 1, 0
    while q % 2 == 0:
        q //= 2
        s += 1

    # Find a quadratic non-residue z.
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

    # x^2 = (1 - y^2) / (A - D * y^2)
    y2 = (y * y) % FIELD_PRIME
    num = (1 - y2) % FIELD_PRIME
    den = (CURVE_A - CURVE_D * y2) % FIELD_PRIME
    x2 = (num * pow(den, -1, FIELD_PRIME)) % FIELD_PRIME

    x = _modular_sqrt(x2, FIELD_PRIME)
    # Force x into the half selected by the sign bit (circomlib convention).
    if (x > _HALF_PRIME) != sign:
        x = (FIELD_PRIME - x) % FIELD_PRIME
    return x, y


def pedersen_hash(data):
    """Tornado-compatible Pedersen hash: the x-coordinate of the babyJub point.

    Matches circomlib's `babyJub.unpackPoint(pedersenHash.hash(data))[0]`, which
    is the field element the Tornado circuits and contracts expect.
    """
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("pedersen_hash expects raw bytes")
    packed = _pedersen.hash(bytes(data))
    x, _ = _unpack_point(packed)
    return x


def create_deposit(web3):
    """Create a new deposit with random nullifier and secret"""
    nullifier = int.from_bytes(os.urandom(31), 'little')
    secret = int.from_bytes(os.urandom(31), 'little')

    preimage = nullifier.to_bytes(31, 'little') + secret.to_bytes(31, 'little')
    commitment = pedersen_hash(preimage)
    nullifier_hash = pedersen_hash(nullifier.to_bytes(31, 'little'))

    note = f"tornado-eth-100-{web3.eth.chain_id}-{to_hex(preimage)}"

    return {
        'nullifier': nullifier,
        'secret': secret,
        'preimage': preimage,
        'commitment': commitment,
        'commitmentHex': to_hex(commitment),
        'nullifierHash': nullifier_hash,
        'nullifierHex': to_hex(nullifier_hash),
        'note': note
    }


def generate_proof(deposit_data, recipient):
    """Generate SNARK proof for withdrawal"""
    # This is a placeholder. In production, you would use the actual
    # SNARK proof generation from the Tornado Cash circuits
    return {
        'proof': [0] * 8,  # Placeholder for actual proof
        'root': deposit_data['commitment'],
        'nullifierHash': deposit_data['nullifierHash']
    }
