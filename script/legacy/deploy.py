"""LEGACY: deploy the original BN254 / Pedersen Tornado set (`uv run mox run legacy/deploy`).

Kept for reference only. BN254 should be treated as insecure (Ethereum Foundation
advisory, 2026-12-06); the maintained deploy script is script/deploy.py (v2).
"""
import boa

from tornadopy.legacy import warn
from tornadopy.paths import INTERFACES, LEGACY_CONTRACTS
from tornadopy.runtime_bytecode import RuntimeBytecodeHandler

Verifier = boa.load_partial(str(LEGACY_CONTRACTS / "LegacyVerifier.vy"))
ETHTornado = boa.load_partial(str(LEGACY_CONTRACTS / "LegacyETHTornado.vy"))
ERC20Tornado = boa.load_partial(str(LEGACY_CONTRACTS / "LegacyERC20Tornado.vy"))


def load_mimcSponge():
    # The MiMCSponge contract is raw circom runtime bytecode (no source), so we bind it to the
    # IHasher interface file to get an interfaceable, callable contract handle.
    return RuntimeBytecodeHandler(
        str(LEGACY_CONTRACTS / "MiMCSponge_bytecode.json"),
        interface_path=str(INTERFACES / "IHasher.vyi"),
    ) # interfaceable ABIContract

def deploy(erc20_token=None):
    # erc20_token: address of an ERC20 to deploy ERC20 Tornado instances against.
    # If None, only the ETH instances are deployed.

    warn()
    deployed_contracts = {}

    mimcSponge = load_mimcSponge().deploy()
    print(f"MiMCSponge deployed at: {mimcSponge.address}")

    deployed_contracts["MiMCSponge"] = mimcSponge

    verifier = Verifier.deploy()
    print(f"Verifier deployed at: {verifier.address}")

    deployed_contracts["Verifier"] = verifier

    for i in range(4):
        # Deploy ETH Tornado
        _eth_denomination = 0.1*(10**i)
        eth_tornado = ETHTornado.deploy(
            verifier.address,
            mimcSponge.address,
            10 ** (17 + i), # 0.1 ETH, 1 ETH, 10 ETH, 100 ETH (in wei)
            20
        )
        __eth_denomination = int(_eth_denomination) if _eth_denomination >= 1 else _eth_denomination
        print(f"ETHTornado of {__eth_denomination} ETH deployed at: {eth_tornado.address}")

        deployed_contracts[f"{__eth_denomination}ETHTornado"] = eth_tornado

        # Deploy ERC20 Tornado (only when an ERC20 token address was provided)
        if erc20_token is not None:
            _erc20_denomination = int(10**i)
            erc20_tornado = ERC20Tornado.deploy(
                verifier.address,
                mimcSponge.address,
                10**18 * _erc20_denomination, # 1, 10, 100, 1000 tokens (in base units)
                20,
                erc20_token
            )
            print(f"ERC20Tornado of {_erc20_denomination} tokens deployed at: {erc20_tornado.address}")

            deployed_contracts[f"{_erc20_denomination}ERC20Tornado"] = erc20_tornado
    
    return deployed_contracts

def moccasin_main():
    return deploy()

