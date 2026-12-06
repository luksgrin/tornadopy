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

tornadopy v2 ERC20Tornado: same behaviour as contracts/legacy/LegacyERC20Tornado.vy, on the
curve-parameterised Tornado base (see Tornado.vy). Educational, not audited; do not
use with real funds.
"""

from . import Tornado
from .interfaces import IHasher
from .interfaces import IVerifier
from ethereum.ercs import IERC20

initializes: Tornado

# Expose the inherited surface (base Tornado + the Merkle tree it initializes) on this
# concrete contract, mirroring the original contract inheritance: isSpent, isKnownRoot, getLastRoot,
# denomination, and the public getters.
exports: (
    Tornado.__interface__,
    Tornado.MerkleTreeWithHistory.__interface__,
)

token: public(IERC20)

@deploy
def __init__(
    _verifier: IVerifier,
    _hasher: IHasher,
    _denomination: uint256,
    _merkleTreeHeight: uint32,
    _fieldSize: uint256,
    _token: IERC20
):
    Tornado.__init__(_verifier, _hasher, _denomination, _merkleTreeHeight, _fieldSize)
    self.token = _token

@external
@payable
@nonreentrant
def deposit(_commitment: bytes32):
    """
    @dev Deposit into the contract. The caller must have approved `denomination` tokens.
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
    assert msg.value == 0, "ETH value is supposed to be 0 for ERC20 instance"
    # `default_return_value=True` mirrors SafeERC20: tolerate tokens that return no value.
    assert extcall self.token.transferFrom(
        msg.sender, self, Tornado.denomination, default_return_value=True
    ), "TransferFrom failed"

@payable # msg.value is not allowed in non-payable functions
def _process_withdrawal(
    _recipient: address,
    _relayer: address,
    _fee: uint256,
    _refund: uint256
):
    assert msg.value == _refund, "Incorrect refund amount received by the contract"
    assert extcall self.token.transfer(
        _recipient, Tornado.denomination - _fee, default_return_value=True
    ), "Transfer failed"
    if _fee > 0:
        assert extcall self.token.transfer(
            _relayer, _fee, default_return_value=True
        ), "Fee transfer failed"
    if _refund > 0:
        # forward the ETH refund to the recipient; on failure, return it to the relayer
        success: bool = raw_call(_recipient, b"", value=_refund, revert_on_failure=False)
        if not success:
            send(_relayer, _refund)

