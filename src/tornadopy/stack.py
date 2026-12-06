"""Deploy and bind the v2 contracts with titanoboa, for a given curve.

Used by ``tornado-demo``, ``tornado-cli test``, ``script/deploy.py``, the tests and the
playground. Everything goes through the active boa env (in-process pyevm by default,
a fork or a live network when set up by moccasin / ``boa.set_network_env``).
"""
import boa
from eth_utils import to_checksum_address

from . import trusted_setup, v2
from .curves import CURVES, DEFAULT_CURVE, get_curve
from .paths import CONTRACTS, INTERFACES
from .runtime_bytecode import RuntimeBytecodeHandler

ETH_TORNADO = CONTRACTS / "ETHTornado.vy"
ERC20_TORNADO = CONTRACTS / "ERC20Tornado.vy"
MOCK_ERC20 = CONTRACTS / "MockERC20.vy"
IHASHER = INTERFACES / "IHasher.vyi"


def deploy_hasher(curve=DEFAULT_CURVE):
    """Deploy the MiMCSponge (k = 0) hasher over ``curve``'s scalar field."""
    return RuntimeBytecodeHandler(str(v2.hasher_bytecode_path(curve)), interface_path=str(IHASHER)).deploy()


def deploy_verifier(curve=DEFAULT_CURVE, quiet=False):
    """Deploy the Verifier.vy emitted by ``tornado-setup`` for ``curve`` (running it if needed)."""
    return boa.load(str(trusted_setup.verifier_path(curve, quiet=quiet)), name=f"Verifier_{get_curve(curve).slug}")


def deploy_eth_tornado(verifier, hasher, denomination, curve=DEFAULT_CURVE, height=v2.TREE_HEIGHT):
    return boa.load(str(ETH_TORNADO), _addr(verifier), _addr(hasher), int(denomination), height,
                    get_curve(curve).scalar_field)


def deploy_erc20_tornado(verifier, hasher, denomination, token, curve=DEFAULT_CURVE, height=v2.TREE_HEIGHT):
    return boa.load(str(ERC20_TORNADO), _addr(verifier), _addr(hasher), int(denomination), height,
                    get_curve(curve).scalar_field, _addr(token))


def eth_tornado_at(address):
    return boa.load_partial(str(ETH_TORNADO)).at(to_checksum_address(str(address)))


def erc20_tornado_at(address):
    return boa.load_partial(str(ERC20_TORNADO)).at(to_checksum_address(str(address)))


def tornado_at(address, currency):
    """Bind a deployed v2 instance (``currency`` "eth" or an ERC20) to its Vyper ABI."""
    return eth_tornado_at(address) if currency == "eth" else erc20_tornado_at(address)


def check_instance_curve(tornado, curve) -> None:
    """Raise ``ValueError`` if ``tornado``'s tree is not over ``curve``'s scalar field."""
    r = get_curve(curve).scalar_field
    field = tornado.FIELD_SIZE()
    if field != r:
        other = [c.id for c in CURVES.values() if c.scalar_field == field]
        raise ValueError(
            f"This Tornado instance works over {other[0] if other else 'an unknown field'}, "
            f"not {get_curve(curve).id}"
        )


def _addr(x):
    return getattr(x, "address", x)
