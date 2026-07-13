// SPDX-License-Identifier: UNLICENSED
pragma solidity ^0.8.29;

import {Test} from "forge-std/Test.sol";
import {console} from "forge-std/console.sol";

import {DeployVerifier} from "../foundry_scripts/Verifier.s.sol";
import {DeployMiMCSponge} from "../foundry_scripts/MiMCSponge.s.sol";
import {VyperDeployer} from "../foundry_scripts/VyperDeployer.s.sol";

import {IVerifier} from "../contracts/Tornado.sol";
import {IHasher} from "../contracts/MerkleTreeWithHistory.sol";


interface IMerkleTreeWithHistory {
    function FIELD_SIZE() external view returns (uint256);
    function ZERO_VALUE() external view returns (uint256);
    function hasher() external view returns (address);
    function levels() external view returns (uint32);
    function filledSubtrees(uint32) external view returns (bytes32);
    function roots(uint32) external view returns (bytes32);
    function zeros(uint32) external pure returns (bytes32);
    function getLastRoot() external view returns (bytes32);
    function currentRootIndex() external view returns (uint32);
    function netIndex() external view returns (uint32);

}

contract ERC20TornadoTest is Test, DeployVerifier, VyperDeployer, DeployMiMCSponge {
    IVerifier verifier;
    IHasher hasher;
    IMerkleTreeWithHistory merkleTree;

    function setUp() public {
        verifier = IVerifier(address(deployVerifier()));
        hasher = IHasher(deployMimcSponge());
    }

    /**
     * @notice Used to test that the setup is working.
     */
    function test_deploy() public {
        merkleTree = IMerkleTreeWithHistory(deployVyperContract(
            "vyper_contracts/MerkleTreeWithHistory.vy",
            abi.encode(
                hasher,
                20
            )
        ));

        merkleTree.FIELD_SIZE();
        merkleTree.ZERO_VALUE();
        merkleTree.currentRootIndex();
        merkleTree.netIndex();
        merkleTree.hasher();
        merkleTree.levels();
        merkleTree.filledSubtrees(0);
        merkleTree.roots(0);
        merkleTree.getLastRoot();
        merkleTree.zeros(0);
        


    }

    /**
     * @notice Does not do anything, just to satisfy the override requirements.
     */
    function run() public override(DeployMiMCSponge, DeployVerifier) {}
}
