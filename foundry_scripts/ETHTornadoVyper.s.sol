// SPDX-License-Identifier: UNLICENSED
pragma solidity ^0.8.13;

import {Script} from "forge-std/Script.sol";

import {IVerifier} from "../contracts/Tornado.sol";
import {ETHTornado} from "../contracts/ETHTornado.sol";
import {IHasher} from "../contracts/MerkleTreeWithHistory.sol";
import {VyperDeployer} from "../foundry_scripts/VyperDeployer.s.sol";

contract DeployETHTornadoVyper is Script, VyperDeployer {
    /// @notice Deploys a new ETHTornado contract.
    /// @param _verifier Address of the verifier contract.
    /// @param _hasher Address of the hasher contract.
    /// @param _denomination Denomination of the ETHTornado.
    /// @param _merkleTreeHeight Height of the Merkle tree.
    /// @return deployed Instance of the deployed ETHTornado.
    function deployETHTornadoVyper(IVerifier _verifier, IHasher _hasher, uint256 _denomination, uint32 _merkleTreeHeight)
        internal
        returns (ETHTornado deployed)
    {
        deployed = ETHTornado(deployVyperContract(
            "vyper_contracts/ETHTornado.vy",
            abi.encode(
                _verifier,
                _hasher,
                _denomination,
                _merkleTreeHeight
            )
        ));
    }
}
