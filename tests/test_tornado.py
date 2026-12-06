"""End-to-end v2 flow under titanoboa, on every registered curve.

setup (session fixture) -> deploy hasher + emitted verifier + Tornado -> deposit ->
prove -> withdraw, plus the ways a withdrawal must fail.
"""
import boa
import pytest

from tornadopy import stack, v2
from tornadopy import proof as tproof
from tornadopy.curves import get_curve

ETH = 10**18
DENOMINATION = ETH
FEE = 10**16
GAS = {}  # curve -> {"deposit": ..., "withdraw": ...}, printed at the end of the session


def b32(x: int) -> bytes:
    return x.to_bytes(32, "big")


@pytest.fixture(scope="session")
def verifier(curve, keys):
    return stack.deploy_verifier(curve, quiet=True)


@pytest.fixture(scope="session")
def hasher(curve):
    return stack.deploy_hasher(curve)


@pytest.fixture
def eth_tornado(curve, verifier, hasher):
    return stack.deploy_eth_tornado(verifier, hasher, DENOMINATION, curve)


def _funded():
    a = boa.env.generate_address()
    boa.env.set_balance(a, 10 * ETH)
    return a


def _deposit(tornado, curve, value=DENOMINATION, sender=None):
    d = v2.create_deposit(curve=curve)
    with boa.env.prank(sender or _funded()):
        tornado.deposit(b32(d["commitment"]), value=value)
    return d


def _proof(tornado, d, recipient, keys, **kw):
    return tproof.generate_proof(tornado, d, recipient, leaves=[d["commitment"]] + kw.pop("extra", []),
                                 keys=keys, quiet=True, **kw)


def test_eth_deposit_and_withdraw_with_relayer(curve, keys, eth_tornado):
    depositor = _funded()
    d = v2.create_deposit(curve=curve)
    with boa.env.prank(depositor):
        eth_tornado.deposit(b32(d["commitment"]), value=DENOMINATION)
    deposit_gas = eth_tornado._computation.get_gas_used()
    assert boa.env.get_balance(eth_tornado.address) == DENOMINATION
    assert eth_tornado.commitments(b32(d["commitment"]))
    assert eth_tornado.FIELD_SIZE() == get_curve(curve).scalar_field

    recipient, relayer = boa.env.generate_address(), boa.env.generate_address()
    pd = _proof(eth_tornado, d, recipient, keys, relayer=relayer, fee=FEE)
    proof_bytes = len(pd["proof"]) // 2 - 1
    assert proof_bytes == (512 if curve == "bls12-381" else 256)  # BN254 proofs fit Bytes[512]
    with boa.env.prank(relayer):
        eth_tornado.withdraw(*tproof.withdraw_args(pd))
    withdraw_gas = eth_tornado._computation.get_gas_used()

    assert boa.env.get_balance(recipient) == DENOMINATION - FEE
    assert boa.env.get_balance(relayer) == FEE
    assert boa.env.get_balance(eth_tornado.address) == 0
    assert eth_tornado.isSpent(b32(d["nullifierHash"]))
    assert eth_tornado.isSpentArray([b32(d["nullifierHash"]), b32(1)]) == [True, False]
    GAS[curve] = {"deposit": deposit_gas, "withdraw": withdraw_gas, "proof bytes": proof_bytes}


def test_double_spend_reverts(curve, keys, eth_tornado):
    d = _deposit(eth_tornado, curve)
    _deposit(eth_tornado, curve)  # keep funds in the pool so only the nullifier check can stop it
    recipient = boa.env.generate_address()
    leaves = [d["commitment"]]
    pd = tproof.generate_proof(eth_tornado, d, recipient, leaves=leaves, keys=keys, quiet=True)
    # (the proof is for the root right after the first deposit, still in the root history)
    eth_tornado.withdraw(*tproof.withdraw_args(pd))
    with boa.reverts("The note has been already spent"):
        eth_tornado.withdraw(*tproof.withdraw_args(pd))
    with pytest.raises(tproof.ProofError, match="already spent"):
        tproof.generate_proof(eth_tornado, d, recipient, leaves=leaves, keys=keys, quiet=True)


@pytest.mark.parametrize("field, index", [("recipient", 3), ("relayer", 4), ("fee", 5), ("refund", 6)])
def test_tampered_public_input_rejected(curve, keys, eth_tornado, field, index):
    d = _deposit(eth_tornado, curve)
    recipient = boa.env.generate_address()
    args = list(tproof.withdraw_args(_proof(eth_tornado, d, recipient, keys, fee=FEE)))
    if field in ("recipient", "relayer"):
        args[index] = boa.env.generate_address()
    else:
        args[index] += 1
    with boa.reverts("Invalid withdraw proof"):
        eth_tornado.withdraw(*args)
    assert not eth_tornado.isSpent(b32(d["nullifierHash"]))


def test_unknown_root_rejected(curve, keys, eth_tornado):
    d = _deposit(eth_tornado, curve)
    recipient = boa.env.generate_address()
    args = list(tproof.withdraw_args(_proof(eth_tornado, d, recipient, keys)))
    args[1] = b32(12345)
    with boa.reverts("Cannot find your merkle root"):
        eth_tornado.withdraw(*args)
    # A valid proof for a tree the contract never had (an extra, undeposited leaf).
    ghost = v2.create_deposit(curve=curve)["commitment"]
    with pytest.raises(tproof.ProofError, match="not known to the contract"):
        _proof(eth_tornado, d, recipient, keys, extra=[ghost])


def test_nullifier_hash_alias_rejected(curve, keys, eth_tornado):
    """nullifierHash + r is the same field element; the contract refuses it before verifying."""
    d = _deposit(eth_tornado, curve)
    args = list(tproof.withdraw_args(_proof(eth_tornado, d, boa.env.generate_address(), keys)))
    args[2] = b32(d["nullifierHash"] + get_curve(curve).scalar_field)
    with boa.reverts("Public input is not a field element"):
        eth_tornado.withdraw(*args)


def test_deposit_checks(curve, eth_tornado):
    c = b32(v2.create_deposit(curve=curve)["commitment"])
    with boa.env.prank(_funded()):
        with boa.reverts("Please send `mixDenomination` ETH along with transaction"):
            eth_tornado.deposit(c, value=DENOMINATION - 1)
        eth_tornado.deposit(c, value=DENOMINATION)
        with boa.reverts("The commitment has been submitted"):
            eth_tornado.deposit(c, value=DENOMINATION)
        with boa.reverts("Right input is greater than field size"):  # leaf index 1: right child
            eth_tornado.deposit(b32(get_curve(curve).scalar_field), value=DENOMINATION)


def test_note_for_other_curve_rejected(curve, keys, eth_tornado):
    other = "bn254" if curve == "bls12-381" else "bls12-381"
    d = v2.create_deposit(curve=other)
    with pytest.raises(tproof.ProofError, match=f"does not work over {other}"):
        tproof.generate_proof(eth_tornado, d, boa.env.generate_address(), leaves=[d["commitment"]],
                              keys=keys, quiet=True)
    with pytest.raises(ValueError, match=f"works over {curve}, not {other}"):
        stack.check_instance_curve(eth_tornado, other)


def test_erc20_flow_with_refund(keys, verifier, hasher, curve):
    if curve != "bls12-381":
        pytest.skip("ERC20 variant exercised once, on the default curve")
    token = boa.load(str(stack.MOCK_ERC20), "Mock DAI", "mDAI", 18)
    denom = 100 * ETH
    tornado = stack.deploy_erc20_tornado(verifier, hasher, denom, token, curve)
    depositor = _funded()
    token.mint(depositor, denom)
    d = v2.create_deposit(curve=curve)
    with boa.env.prank(depositor):
        token.approve(tornado.address, denom)
        with boa.reverts("ETH value is supposed to be 0 for ERC20 instance"):
            tornado.deposit(b32(d["commitment"]), value=1)
        tornado.deposit(b32(d["commitment"]))
    assert token.balanceOf(tornado.address) == denom

    recipient, relayer = boa.env.generate_address(), _funded()
    fee, refund = 3 * ETH, ETH // 100
    pd = _proof(tornado, d, recipient, keys, relayer=relayer, fee=fee, refund=refund)
    with boa.env.prank(relayer):
        with boa.reverts("Incorrect refund amount received by the contract"):
            tornado.withdraw(*tproof.withdraw_args(pd))
        tornado.withdraw(*tproof.withdraw_args(pd), value=refund)
    assert token.balanceOf(recipient) == denom - fee
    assert token.balanceOf(relayer) == fee
    assert boa.env.get_balance(recipient) == refund
    assert token.balanceOf(tornado.address) == 0


def test_report_gas(curve):
    """Not a check: prints the execution gas measured by the flow test (run with -s)."""
    if curve in GAS:
        g = GAS[curve]
        print(f"\n[{curve}] deposit {g['deposit']:,} gas, withdraw {g['withdraw']:,} gas "
              f"(execution only, no 21000 base / calldata), proof {g['proof bytes']} bytes")
