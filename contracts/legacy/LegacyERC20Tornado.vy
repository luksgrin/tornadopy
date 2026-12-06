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

from . import LegacyTornado as Tornado
from ..interfaces import IHasher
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
    _verifier: Tornado.Verifier.__interface__,
    _hasher: IHasher,
    _denomination: uint256,
    _merkleTreeHeight: uint32,
    _token: IERC20
):
    Tornado.__init__(_verifier, _hasher, _denomination, _merkleTreeHeight)
    self.token = _token

@external
@payable
@nonreentrant
def deposit(_commitment: bytes32):
    """
    @dev Deposit into the contract. The caller must have approved `denomination` tokens.
    @param _commitment the note commitment, which is PedersenHash(nullifier + secret)
    """
    leaf_index: uint32 = Tornado._deposit(_commitment)
    self._process_deposit()
    Tornado._emit_deposit(_commitment, leaf_index)

@external
@payable
@nonreentrant
def withdraw(
    _proof: Bytes[256],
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

