#pragma version ^0.4.3

"""
@title MerkleTreeWithHistory (curve-agnostic)
@notice Same behaviour as contracts/legacy/LegacyMerkleTreeWithHistory.vy, but nothing about
        the field is hard-coded: the scalar field modulus r is a constructor
        argument (immutable), the zero leaf is keccak256("tornado") mod r, and
        the zero subtree roots are computed by calling the hasher once at
        deployment and kept as an immutable array (code-copied on read, so an
        insert costs the same as reading the legacy hard-coded table).
        The hasher must be the MiMCSponge (k = 0) contract over that same field,
        e.g. contracts/MiMCSponge_<curve>_bytecode.json.
@dev    Use it as a module exactly like the legacy tree:
            import MerkleTreeWithHistory
            initializes: MerkleTreeWithHistory
            ...
            MerkleTreeWithHistory.__init__(_hasher, _levels, _field_size)
"""

from .interfaces import IHasher

MAX_LEVELS: constant(uint32) = 32

FIELD_SIZE: public(immutable(uint256))
ZERO_VALUE: public(immutable(uint256)) # = keccak256("tornado") % FIELD_SIZE
ZEROS: immutable(bytes32[MAX_LEVELS])
hasher: public(immutable(IHasher))

levels: public(uint32)


# The following variables are made public for easier testing and debugging and
# are not supposed to be accessed in regular code

# filledSubtrees and roots could be bytes32[size], but using mappings makes it cheaper because
# it removes index range check on every interaction

filledSubtrees: public(HashMap[uint32, bytes32])
roots: public(HashMap[uint32, bytes32])

ROOT_HISTORY_SIZE: public(constant(uint32)) = 30

currentRootIndex: public(uint32)
netIndex: public(uint32)

@deploy
def __init__(_hasher: IHasher, _levels: uint32, _field_size: uint256):
    assert _levels > 0, "Tree levels should be greater than zero"
    assert _levels < 32, "Tree levels should be less than 32"
    assert _field_size > 1, "Invalid field size"

    hasher = _hasher
    FIELD_SIZE = _field_size
    self.levels = _levels

    # Zero subtree roots: zeros[0] = keccak256("tornado") % r, zeros[i+1] = H(zeros[i], zeros[i])
    zero_value: uint256 = convert(keccak256("tornado"), uint256) % _field_size
    ZERO_VALUE = zero_value
    zs: bytes32[MAX_LEVELS] = empty(bytes32[MAX_LEVELS])
    zs[0] = convert(zero_value, bytes32)
    for i: uint32 in range(1, MAX_LEVELS):
        zs[i] = self._hash_left_right(_hasher, zs[i - 1], zs[i - 1])
    ZEROS = zs

    # First fill a subtree with zero values
    for i: uint32 in range(_levels, bound=MAX_LEVELS):
        self.filledSubtrees[i] = zs[i]

    # NOTE: same initial root as the legacy contract (and tornado-core): zeros(levels - 1).
    self.roots[0] = zs[_levels - 1]

@external
@view
def hashLeftRight(
    _hasher: IHasher,
    _left: bytes32,
    _right: bytes32
    ) -> bytes32:
    return self._hash_left_right(_hasher, _left, _right)

@view
def _hash_left_right(
    _hasher: IHasher,
    _left: bytes32,
    _right: bytes32
    ) -> bytes32:
    assert convert(_left, uint256) < FIELD_SIZE, "Left input is greater than field size"
    assert convert(_right, uint256) < FIELD_SIZE, "Right input is greater than field size"
    R: uint256 = convert(_left, uint256)
    C: uint256 = 0
    (R, C) = staticcall _hasher.MiMCSponge(R, C)
    R = uint256_addmod(R, convert(_right, uint256), FIELD_SIZE)
    (R, C) = staticcall _hasher.MiMCSponge(R, C)
    return convert(R, bytes32)

def _insert(_leaf: bytes32) -> uint32:
    _next_index: uint32 = self.netIndex
    assert _next_index != 2 ** self.levels, "Merkle tree is full. No more leaves can be added"
    current_index: uint32 = _next_index
    current_level_hash: bytes32 = _leaf
    left: bytes32 = empty(bytes32)
    right: bytes32 = empty(bytes32)

    for i: uint32 in range(self.levels, bound=MAX_LEVELS):
        if current_index % 2 == 0:
            left = current_level_hash
            right = ZEROS[i]
            self.filledSubtrees[i] = current_level_hash
        else:
            left = self.filledSubtrees[i]
            right = current_level_hash
        current_level_hash = self._hash_left_right(hasher, left, right)
        current_index //= 2

    new_root_index: uint32 = (self.currentRootIndex + 1) % ROOT_HISTORY_SIZE
    self.currentRootIndex = new_root_index
    self.roots[new_root_index] = current_level_hash
    self.netIndex = _next_index + 1
    return _next_index

@external
@view
def isKnownRoot(_root: bytes32) -> bool:
    """@dev Checks if the root is present in the root history
    """
    return self._is_known_root(_root)

@view
def _is_known_root(_root: bytes32) -> bool:
    """@dev Checks if the root is present in the root history
    """
    if _root == empty(bytes32): return False
    i: uint32 = self.currentRootIndex
    for _: uint32 in range(ROOT_HISTORY_SIZE):
        if self.roots[i] == _root:
            return True
        if i == 0:
            i = ROOT_HISTORY_SIZE
        i -= 1
    return False

@external
@view
def getLastRoot() -> bytes32:
    """@dev Returns the last root
    """
    return self.roots[self.currentRootIndex]

@external
@view
def zeros(i: uint32) -> bytes32:
    """@dev provides Zero (Empty) elements for a MiMC MerkleTree. Up to 32 levels
    """
    return self._zeros(i)

@view
def _zeros(i: uint32) -> bytes32:
    assert i < MAX_LEVELS, "Index out of bounds"
    return ZEROS[i]
