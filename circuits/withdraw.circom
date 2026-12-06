pragma circom 2.0.0;

// v2 withdraw circuit (curve-agnostic source).
//
// Same statement as circuits/legacy/withdraw.circom, but the note hashes are
// MiMCSponge over the circuit field instead of Pedersen on Baby Jubjub:
//
//   commitment    = MiMCSponge(nullifier, secret)  with key 1
//   nullifierHash = MiMCSponge(nullifier)          with key 2
//   tree nodes    = MiMCSponge(left, right)        with key 0
//
// This file has no `main` and no round constants. Compile one of the generated
// entry points instead, which pick the curve by including its constants:
//
//   circom withdraw_bn254.circom     --prime bn128    --r1cs --wasm
//   circom withdraw_bls12_381.circom --prime bls12381 --r1cs --wasm

include "merkleTree.circom";

// computes the note commitment and nullifier hash, domain-separated by MiMC key
template CommitmentHasher() {
    signal input nullifier;
    signal input secret;
    signal output commitment;
    signal output nullifierHash;

    component commitmentHasher = MiMCSponge(2, 220, 1);
    commitmentHasher.ins[0] <== nullifier;
    commitmentHasher.ins[1] <== secret;
    commitmentHasher.k <== 1;

    component nullifierHasher = MiMCSponge(1, 220, 1);
    nullifierHasher.ins[0] <== nullifier;
    nullifierHasher.k <== 2;

    commitment <== commitmentHasher.outs[0];
    nullifierHash <== nullifierHasher.outs[0];
}

// Verifies that commitment that corresponds to given secret and nullifier is included in the merkle tree of deposits
template Withdraw(levels) {
    signal input root;
    signal input nullifierHash;
    signal input recipient; // not taking part in any computations
    signal input relayer;  // not taking part in any computations
    signal input fee;      // not taking part in any computations
    signal input refund;   // not taking part in any computations
    signal input nullifier;
    signal input secret;
    signal input pathElements[levels];
    signal input pathIndices[levels];

    component hasher = CommitmentHasher();
    hasher.nullifier <== nullifier;
    hasher.secret <== secret;
    hasher.nullifierHash === nullifierHash;

    component tree = MerkleTreeChecker(levels);
    tree.leaf <== hasher.commitment;
    tree.root <== root;
    for (var i = 0; i < levels; i++) {
        tree.pathElements[i] <== pathElements[i];
        tree.pathIndices[i] <== pathIndices[i];
    }

    // Add hidden signals to make sure that tampering with recipient or fee will invalidate the snark proof
    // Most likely it is not required, but it's better to stay on the safe side and it only takes 2 constraints
    // Squares are used to prevent optimizer from removing those constraints
    signal recipientSquare;
    signal feeSquare;
    signal relayerSquare;
    signal refundSquare;
    recipientSquare <== recipient * recipient;
    feeSquare <== fee * fee;
    relayerSquare <== relayer * relayer;
    refundSquare <== refund * refund;
}
