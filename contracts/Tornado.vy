#pragma version ^0.4.3

"""
https://tornado.cash

d888888P                                           dP              a88888b.                   dP
   88                                              88             d8'   `88                   88
   88    .d8888b. 88d888b. 88d888b. .d8888b. .d888b88 .d8888b.    88        .d8888b. .d8888b. 88d888b.
   88    88'  `88 88'  `88 88'  `88 88'  `88 88'  `88 88'  `88    88        88'  `88 Y8ooooo. 88'  `88
   88    88.  .88 88       88    88 88.  .88 88.  .88 88.  .88 dP Y8.   .88 88.  .88       88 88    88
   dP    `88888P' dP       dP    dP `88888P8 `88888P8 `88888P' 88  Y88888P' `88888P8 `88888P' dP    dP
ooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooooo

tornadopy v2: the Tornado base module, curve-parameterised. Educational, not audited;
do not use with real funds.

Same deposit / withdraw logic as the original contract (contracts/legacy/LegacyTornado.vy):
nullifier tracking, a 30-root history, fee / refund / relayer handling and the same
events. What changed:

* the Merkle tree is contracts/MerkleTreeWithHistory.vy, which takes the scalar field
  modulus r of the selected curve at construction (BLS12-381 by default, BN254
  selectable);
* note commitments are MiMCSponge(nullifier, secret) with key 1 instead of a Pedersen
  hash (computed off-chain and in the circuit; the contract only stores them);
* the verifier is any contract implementing interfaces/IVerifier.vyi, and proofs are
  passed as Bytes[512]: a BLS12-381 proof is 512 bytes, a BN254 proof (256 bytes) fits;
* every public input of the proof is checked to be < r here, before the verifier is
  called, so no input can alias another one modulo r whatever the verifier does.
"""

from . import MerkleTreeWithHistory
from .interfaces import IHasher
from .interfaces import IVerifier

initializes: MerkleTreeWithHistory

#: Upper bound of a proof. BLS12-381 proofs are exactly 512 bytes, BN254 proofs 256.
MAX_PROOF_SIZE: constant(uint256) = 512

verifier: public(immutable(IVerifier))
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
    _verifier: IVerifier,
    _hasher: IHasher,
    _denomination: uint256,
    _merkleTreeHeight: uint32,
    _fieldSize: uint256
):
    """
    @param _verifier the Groth16 withdraw verifier for the selected curve and setup
    @param _hasher the MiMCSponge (k = 0) hasher over the same curve's scalar field
    @param _denomination the fixed amount of every deposit
    @param _merkleTreeHeight the tree height the withdraw circuit was built for (20)
    @param _fieldSize the scalar field modulus r of the curve (the circuit's field)
    """
    assert _denomination > 0, "denomination should be greater than 0"
    MerkleTreeWithHistory.__init__(_hasher, _merkleTreeHeight, _fieldSize)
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
    @param _commitment the note commitment, MiMCSponge(nullifier, secret) with key 1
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
    _proof: Bytes[MAX_PROOF_SIZE],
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
      - the relayer, and the optional fee that goes to it
      - the refund (ETH forwarded to the recipient by the relayer, ERC20 only)
    The variant calls this, then its own `_process_withdrawal`, then `_emit_withdrawal`.
    """
    assert _fee <= self.denomination, "Fee exceeds transfer value"
    assert not self.nullifierHashes[_nullifier_hash], "The note has been already spent"
    assert MerkleTreeWithHistory._is_known_root(_root), "Cannot find your merkle root" # Make sure to use a recent one
    public_inputs: uint256[6] = [
        convert(_root, uint256),
        convert(_nullifier_hash, uint256),
        convert(_recipient, uint256),
        convert(_relayer, uint256),
        _fee,
        _refund
    ]
    # Every public input must be a canonical field element. The nullifier hash is the one
    # that matters: if a verifier reduced inputs mod r, `nullifierHash + r` would verify
    # with the same proof and spend the note twice. Addresses are 160-bit and the root is
    # a known tree root (both always < r); fee <= denomination and the refund are checked
    # too, so this does not depend on the verifier's own range checks.
    for x: uint256 in public_inputs:
        assert x < MerkleTreeWithHistory.FIELD_SIZE, "Public input is not a field element"
    assert staticcall verifier.verifyProof(_proof, public_inputs), "Invalid withdraw proof"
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
