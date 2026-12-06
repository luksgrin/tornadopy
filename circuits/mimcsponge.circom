pragma circom 2.0.0;

// MiMCSponge over the circuit's scalar field — circomlib's construction with the
// round constants factored out so the same template serves every curve.
//
// This file does NOT define the constants: the entry point must also include
// exactly one generated `mimcsponge_constants_<curve>.circom`, which defines
// `function MIMCSPONGE_C()` returning the 220 round constants reduced mod that
// curve's r (see script/gen_v2_artifacts.py), and be compiled with the matching
// `circom --prime`.
//
// No circomlib gadget is used: circomlib's mimcsponge.circom hard-codes the
// BN254 constants.

// Sponge with rate 1: absorbs ins[i] into the left branch, one Feistel
// permutation per input, then squeezes nOutputs left-branch values.
template MiMCSponge(nInputs, nRounds, nOutputs) {
    signal input ins[nInputs];
    signal input k;
    signal output outs[nOutputs];

    var i;

    component S[nInputs + nOutputs - 1];

    for (i = 0; i < nInputs; i++) {
        S[i] = MiMCFeistel(nRounds);
        S[i].k <== k;
        if (i == 0) {
            S[i].xL_in <== ins[0];
            S[i].xR_in <== 0;
        } else {
            S[i].xL_in <== S[i-1].xL_out + ins[i];
            S[i].xR_in <== S[i-1].xR_out;
        }
    }

    outs[0] <== S[nInputs - 1].xL_out;

    for (i = 0; i < nOutputs - 1; i++) {
        S[nInputs + i] = MiMCFeistel(nRounds);
        S[nInputs + i].k <== k;
        S[nInputs + i].xL_in <== S[nInputs + i - 1].xL_out;
        S[nInputs + i].xR_in <== S[nInputs + i - 1].xR_out;
        outs[i + 1] <== S[nInputs + i].xL_out;
    }
}

// One Feistel permutation: round i computes t = k + xL + c[i] and
// (xL, xR) <- (xR + t^5, xL); the last round only updates xR.
template MiMCFeistel(nrounds) {
    signal input xL_in;
    signal input xR_in;
    signal input k;
    signal output xL_out;
    signal output xR_out;

    var c[220] = MIMCSPONGE_C();
    assert(nrounds == 220);

    var t;
    signal t2[nrounds];
    signal t4[nrounds];
    signal xL[nrounds-1];
    signal xR[nrounds-1];

    for (var i = 0; i < nrounds; i++) {
        t = (i == 0) ? k + xL_in : k + xL[i-1] + c[i];
        t2[i] <== t * t;
        t4[i] <== t2[i] * t2[i];
        if (i < nrounds - 1) {
            var aux = (i == 0) ? xR_in : xR[i-1];
            xL[i] <== aux + t4[i] * t;
            xR[i] <== (i == 0) ? xL_in : xL[i-1];
        } else {
            xR_out <== xR[i-1] + t4[i] * t;
            xL_out <== xL[i-1];
        }
    }
}
