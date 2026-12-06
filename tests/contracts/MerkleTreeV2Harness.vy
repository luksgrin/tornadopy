#pragma version ^0.4.3

# Test harness: consumes contracts/MerkleTreeWithHistory.vy as a module (the
# way Tornado.vy does) and exposes insert + gas probes.

from contracts import MerkleTreeWithHistory
from contracts.interfaces import IHasher

initializes: MerkleTreeWithHistory

exports: MerkleTreeWithHistory.__interface__

@deploy
def __init__(_hasher: IHasher, _levels: uint32, _field_size: uint256):
    MerkleTreeWithHistory.__init__(_hasher, _levels, _field_size)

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
