#! /bin/bash

forge script foundry_scripts/Deploy.s.sol \
--sig "run(address[],uint256[])" \
"[0x5FbDB2315678afecb367f032d93F642f64180aa3]" \
"[100000000000000000000]" \
--broadcast \
--rpc-url 127.0.0.1:8545 \
--private-key $PRIVATE_KEY