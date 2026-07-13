pragma solidity ^0.8.13;

import {Script, console} from "forge-std/Script.sol";

contract VyperDeployer is Script {

    function deployBytecode(bytes memory bytecode) internal returns (address deployedAddress) {
        console.logBytes(bytecode);
        assembly {
            deployedAddress := create(0, add(bytecode, 0x20), mload(bytecode))
            if iszero(deployedAddress) {
                revert(0, 0)
            }
        }
    }

    function deployVyperContract(string memory vyperFilePath, bytes memory constructorArgs) internal returns (address deployedAddress) {
        string[] memory deployCommand = new string[](4);
        deployCommand[0] = "uv";
        deployCommand[1] = "run";
        deployCommand[2] = "vyper";
        deployCommand[3] = vyperFilePath;

        bytes memory bytecode = vm.ffi(deployCommand);
        deployedAddress = deployBytecode(
            bytes.concat(
                bytecode,
                constructorArgs
            )
        );
    }

    function run(
        string memory vyperFilePath,
        bytes memory constructorArgs // ABI encoded constructor arguments
    ) public {
        deployVyperContract(vyperFilePath, constructorArgs);
    }
}