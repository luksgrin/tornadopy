#pragma version ^0.4.3

# Test harness for the legacy contracts/MerkleTreeWithHistory.vy (gas baseline).
# The legacy module imports `interfaces` relative to contracts/, so it is loaded
# with contracts/ on the search path.

import MerkleTreeWithHistory
from interfaces import IHasher

initializes: MerkleTreeWithHistory

exports: MerkleTreeWithHistory.__interface__

@deploy
def __init__(_hasher: IHasher, _levels: uint32):
    MerkleTreeWithHistory.__init__(_hasher, _levels)

@external
def insert(_leaf: bytes32) -> uint32:
    return MerkleTreeWithHistory._insert(_leaf)

@external
def insert_gas(_leaf: bytes32) -> uint256:
    g: uint256 = msg.gas
    MerkleTreeWithHistory._insert(_leaf)
    return g - msg.gas

@external
@view
def hash_gas(_left: bytes32, _right: bytes32) -> uint256:
    g: uint256 = msg.gas
    MerkleTreeWithHistory._hash_left_right(MerkleTreeWithHistory.hasher, _left, _right)
    return g - msg.gas
