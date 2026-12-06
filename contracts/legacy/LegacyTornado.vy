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

from . import LegacyMerkleTreeWithHistory as MerkleTreeWithHistory
from . import LegacyVerifier as Verifier
from ..interfaces import IHasher

initializes: MerkleTreeWithHistory

verifier: public(immutable(Verifier.__interface__))
denomination: public(uint256)

nullifierHashes: public(HashMap[bytes32, bool])
# we store all commitments just to prevent accidental deposits with the same commitment
commitments: public(HashMap[bytes32, bool])

event Deposit:
    commitment: indexed(bytes32)
    leafIndex: uint32
    timestamp: uint256

event Withdrawal:
    to: address
    nullifierHash: bytes32
    relayer: address
    fee: uint256

@deploy
def __init__(
    _verifier: Verifier.__interface__,
    _hasher: IHasher,
    _denomination: uint256,
    _merkleTreeHeight: uint32
):
    assert _denomination > 0, "denomination should be greater than 0"
    MerkleTreeWithHistory.__init__(_hasher, _merkleTreeHeight)
    verifier = _verifier
    self.denomination = _denomination
    
# NOTE: Vyper 0.4.x has no abstract modules (@abstract/@override), so the base cannot
# call a `_process_deposit`/`_process_withdrawal` hook back in the concrete variant.
# Instead, this module exposes the shared deposit/withdraw flow as ordered internal
# helpers, and each concrete variant (e.g. ETHTornado.vy) defines the external
# `deposit`/`withdraw` entrypoints that call these around its own process step, keeping
# the exact original ordering (insert -> _process_deposit -> emit, and
# verify/spend -> _process_withdrawal -> emit).

def _deposit(_commitment: bytes32) -> uint32:
    """
    @dev Shared deposit logic: record the commitment and insert it into the tree.
    The variant calls this, then its own `_process_deposit`, then `_emit_deposit`.
    @param _commitment the note commitment, which is PedersenHash(nullifier + secret)
    """
    assert not self.commitments[_commitment], "The commitment has been submitted"
    leaf_index: uint32 = MerkleTreeWithHistory._insert(_commitment)
    self.commitments[_commitment] = True
    return leaf_index

def _emit_deposit(_commitment: bytes32, _leaf_index: uint32):
    """@dev Emit the Deposit event (called by the variant after `_process_deposit`)."""
    log Deposit(
        commitment=_commitment,
        leafIndex=_leaf_index,
        timestamp=block.timestamp
    )

def _withdraw_verify_and_spend(
    _proof: Bytes[256],
    _root: bytes32,
    _nullifier_hash: bytes32,
    _recipient: address,
    _relayer: address,
    _fee: uint256,
    _refund: uint256
):
    """
    @dev Shared withdrawal checks: validate fee/nullifier/root, verify the zkSNARK proof,
    and mark the nullifier spent. `input` array consists of:
      - merkle root of all deposits in the contract
      - hash of unique deposit nullifier to prevent double spends
      - the recipient of funds
      - optional fee that goes to the transaction sender (usually a relay)
    The variant calls this, then its own `_process_withdrawal`, then `_emit_withdrawal`.
    """
    assert _fee <= self.denomination, "Fee exceeds transfer value"
    assert not self.nullifierHashes[_nullifier_hash], "The note has been already spent"
    assert MerkleTreeWithHistory._is_known_root(_root), "Cannot find your merkle root" # Make sure to use a recent one
    assert staticcall verifier.verifyProof(
        _proof,
        [
            convert(_root, uint256),
            convert(_nullifier_hash, uint256),
            convert(_recipient, uint256),
            convert(_relayer, uint256),
            _fee,
            _refund
        ]
    ), "Invalid withdraw proof"
    self.nullifierHashes[_nullifier_hash] = True

def _emit_withdrawal(_recipient: address, _nullifier_hash: bytes32, _relayer: address, _fee: uint256):
    """@dev Emit the Withdrawal event (called by the variant after `_process_withdrawal`)."""
    log Withdrawal(
        to=_recipient,
        nullifierHash=_nullifier_hash,
        relayer=_relayer,
        fee=_fee
    )

@external
@view
def isSpent(_nullifier_hash: bytes32) -> bool:
    """@dev Whether the note is already spent
    """
    return self.nullifierHashes[_nullifier_hash]

@external
@view
def isSpentArray(_nullifier_hashes: DynArray[bytes32, 100]) -> DynArray[bool, 100]:
    """@dev Whether the notes are already spent
    """
    spent: DynArray[bool, 100] = []
    for i: uint64 in range(convert(len(_nullifier_hashes), uint64), bound=max_value(uint64)):
        spent.append(self.nullifierHashes[_nullifier_hashes[i]])
    return spent