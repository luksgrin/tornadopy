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

tornadopy v2 ETHTornado: same behaviour as contracts/legacy/LegacyETHTornado.vy, on the
curve-parameterised Tornado base (see Tornado.vy). Educational, not audited; do not
use with real funds.
"""

from . import Tornado
from .interfaces import IHasher
from .interfaces import IVerifier

initializes: Tornado

# Expose the inherited surface (base Tornado + the Merkle tree it initializes) on this
# concrete contract, mirroring the original contract inheritance: isSpent, isKnownRoot, getLastRoot,
# denomination, and the public getters.
exports: (
    Tornado.__interface__,
    Tornado.MerkleTreeWithHistory.__interface__,
)

@deploy
def __init__(
    _verifier: IVerifier,
    _hasher: IHasher,
    _denomination: uint256,
    _merkleTreeHeight: uint32,
    _fieldSize: uint256
):
    Tornado.__init__(_verifier, _hasher, _denomination, _merkleTreeHeight, _fieldSize)

@external
@payable
@nonreentrant
def deposit(_commitment: bytes32):
    """
    @dev Deposit ETH into the contract. The caller must send `denomination` ETH.
    @param _commitment the note commitment, MiMCSponge(nullifier, secret) with key 1
    """
    leaf_index: uint32 = Tornado._deposit(_commitment)
    self._process_deposit()
    Tornado._emit_deposit(_commitment, leaf_index)

@external
@payable
@nonreentrant
def withdraw(
    _proof: Bytes[Tornado.MAX_PROOF_SIZE],
    _root: bytes32,
    _nullifier_hash: bytes32,
    _recipient: address,
    _relayer: address,
    _fee: uint256,
    _refund: uint256
):
    """@dev Withdraw a note to `_recipient`; `_proof` is a zkSNARK proof over the public inputs."""
    Tornado._withdraw_verify_and_spend(_proof, _root, _nullifier_hash, _recipient, _relayer, _fee, _refund)
    self._process_withdrawal(_recipient, _relayer, _fee, _refund)
    Tornado._emit_withdrawal(_recipient, _nullifier_hash, _relayer, _fee)

@payable # msg.value is not allowed in non-payable functions
def _process_deposit():
    assert msg.value == Tornado.denomination, "Please send `mixDenomination` ETH along with transaction"

@payable # msg.value is not allowed in non-payable functions
def _process_withdrawal(
    _recipient: address,
    _relayer: address,
    _fee: uint256,
    _refund: uint256
):
    assert msg.value == 0, "Message value is supposed to be zero for ETH instance"
    assert _refund == 0, "Refund value is supposed to be zero for ETH instance"
    raw_call(_recipient, b"", value=Tornado.denomination - _fee)
    if _fee > 0:
        raw_call(_relayer, b"", value=_fee)
