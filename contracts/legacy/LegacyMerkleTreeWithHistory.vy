#pragma version ^0.4.3

# LEGACY (BN254 / Pedersen on Baby Jubjub). ABI-compatible with the original mainnet
# Tornado Cash contracts and kept only to interact with them, for historical and
# educational reasons. BN254 should be treated as insecure (Ethereum Foundation advisory,
# 2026-12-06). The maintained contracts are the ones in contracts/ (curve-parameterised v2).

""" 
https://tornado.cash

d888888P                                           dP              a88888b.                   dP
   88                                              88             d8'   `88                   88
   88    .d8888b. 88d888b. 88d888b. .d8888b. .d888b88 .d8888b.    88        .d8888b. .d8888b. 88d888b.
   88    88'  `88 88'  `88 88'  `88 88'  `88 88'  `88 88'  `88    88        88'  `88 Y8ooooo. 88'  `88
   88    88.  .88 88       88    88 88.  .88 88.  .88 88.  .88 dP Y8.   .88 88.  .88       88 88    88
   dP    `88888P' dP       dP    dP `88888P8 `88888P8 `88888P' 88  Y88888P' `88888P8 `88888P' dP    dP
ooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooo

Re-implemented in Vyper. Behavior is unchanged.
-- luksgrin, 2026-07-16
"""

from ..interfaces import IHasher

FIELD_SIZE: public(constant(uint256)) = 21888242871839275222246405745257275088548364400416034343698204186575808495617
ZERO_VALUE: public(constant(uint256)) = 21663839004416932945382355908790599225266501822907911457504978515578255421292 # = keccak256("tornado") % FIELD_SIZE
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
def __init__(_hasher: IHasher, _levels: uint32):
    assert _levels > 0, "Tree levels should be greater than zero"
    assert _levels < 32, "Tree levels should be less than 32"

    hasher = _hasher
    self.levels = _levels

    # First fill a subtree with zero values
    current_zero: uint256 = ZERO_VALUE
    for i: uint32 in range(self.levels, bound=max_value(uint32)):
        self.filledSubtrees[i] = self._zeros(i)

    self.roots[0] = self._zeros(self.levels - 1)

@external
@pure
def hashLeftRight(
    _hasher: IHasher,
    _left: bytes32,
    _right: bytes32
    ) -> bytes32:
    return self._hash_left_right(_hasher, _left, _right)

@pure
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

    for i: uint32 in range(self.levels, bound=max_value(uint32)):
        if current_index % 2 == 0:
            left = current_level_hash
            right = self._zeros(i)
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
@pure
def zeros(i: uint32) -> bytes32:
    """@dev provides Zero (Empty) elements for a MiMC MerkleTree. Up to 32 levels
    """
    return self._zeros(i)

@pure
def _zeros(i: uint32) -> bytes32:
    """@dev provides Zero (Empty) elements for a MiMC MerkleTree. Up to 32 levels
    """
    if i == 0: return 0x2fe54c60d3acabf3343a35b6eba15db4821b340f76e741e2249685ed4899af6c
    elif i == 1: return 0x256a6135777eee2fd26f54b8b7037a25439d5235caee224154186d2b8a52e31d
    elif i == 2: return 0x1151949895e82ab19924de92c40a3d6f7bcb60d92b00504b8199613683f0c200
    elif i == 3: return 0x20121ee811489ff8d61f09fb89e313f14959a0f28bb428a20dba6b0b068b3bdb
    elif i == 4: return 0x0a89ca6ffa14cc462cfedb842c30ed221a50a3d6bf022a6a57dc82ab24c157c9
    elif i == 5: return 0x24ca05c2b5cd42e890d6be94c68d0689f4f21c9cec9c0f13fe41d566dfb54959
    elif i == 6: return 0x1ccb97c932565a92c60156bdba2d08f3bf1377464e025cee765679e604a7315c
    elif i == 7: return 0x19156fbd7d1a8bf5cba8909367de1b624534ebab4f0f79e003bccdd1b182bdb4
    elif i == 8: return 0x261af8c1f0912e465744641409f622d466c3920ac6e5ff37e36604cb11dfff80
    elif i == 9: return 0x0058459724ff6ca5a1652fcbc3e82b93895cf08e975b19beab3f54c217d1c007
    elif i == 10: return 0x1f04ef20dee48d39984d8eabe768a70eafa6310ad20849d4573c3c40c2ad1e30
    elif i == 11: return 0x1bea3dec5dab51567ce7e200a30f7ba6d4276aeaa53e2686f962a46c66d511e5
    elif i == 12: return 0x0ee0f941e2da4b9e31c3ca97a40d8fa9ce68d97c084177071b3cb46cd3372f0f
    elif i == 13: return 0x1ca9503e8935884501bbaf20be14eb4c46b89772c97b96e3b2ebf3a36a948bbd
    elif i == 14: return 0x133a80e30697cd55d8f7d4b0965b7be24057ba5dc3da898ee2187232446cb108
    elif i == 15: return 0x13e6d8fc88839ed76e182c2a779af5b2c0da9dd18c90427a644f7e148a6253b6
    elif i == 16: return 0x1eb16b057a477f4bc8f572ea6bee39561098f78f15bfb3699dcbb7bd8db61854
    elif i == 17: return 0x0da2cb16a1ceaabf1c16b838f7a9e3f2a3a3088d9e0a6debaa748114620696ea
    elif i == 18: return 0x24a3b3d822420b14b5d8cb6c28a574f01e98ea9e940551d2ebd75cee12649f9d
    elif i == 19: return 0x198622acbd783d1b0d9064105b1fc8e4d8889de95c4c519b3f635809fe6afc05
    elif i == 20: return 0x29d7ed391256ccc3ea596c86e933b89ff339d25ea8ddced975ae2fe30b5296d4
    elif i == 21: return 0x19be59f2f0413ce78c0c3703a3a5451b1d7f39629fa33abd11548a76065b2967
    elif i == 22: return 0x1ff3f61797e538b70e619310d33f2a063e7eb59104e112e95738da1254dc3453
    elif i == 23: return 0x10c16ae9959cf8358980d9dd9616e48228737310a10e2b6b731c1a548f036c48
    elif i == 24: return 0x0ba433a63174a90ac20992e75e3095496812b652685b5e1a2eae0b1bf4e8fcd1
    elif i == 25: return 0x019ddb9df2bc98d987d0dfeca9d2b643deafab8f7036562e627c3667266a044c
    elif i == 26: return 0x2d3c88b23175c5a5565db928414c66d1912b11acf974b2e644caaac04739ce99
    elif i == 27: return 0x2eab55f6ae4e66e32c5189eed5c470840863445760f5ed7e7b69b2a62600f354
    elif i == 28: return 0x002df37a2642621802383cf952bf4dd1f32e05433beeb1fd41031fb7eace979d
    elif i == 29: return 0x104aeb41435db66c3e62feccc1d6f5d98d0a0ed75d1374db457cf462e3a1f427
    elif i == 30: return 0x1f3c6fd858e9a7d4b0d1f38e256a09d81d5a5e3c963987e2d4b814cfab7c6ebb
    elif i == 31: return 0x2c7a07d20dff79d01fecedc1134284a8d08436606c93693b67e333f671bf69cc
    else: raise "Index out of bounds"