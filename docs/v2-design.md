# tornadopy v2: field-generic hashing

## Why

The original Tornado Cash stack is tied to BN254 at three levels:

1. Groth16 proofs over the BN254 pairing;
2. note commitments and nullifier hashes computed with a **Pedersen hash on
   Baby Jubjub**, a twisted Edwards curve defined over BN254's scalar field.
   Its collision resistance rests on the elliptic-curve discrete log problem
   in Baby Jubjub's ~251-bit subgroup;
3. a MiMCSponge Merkle tree over BN254's scalar field.

On 2026-12-06 the Ethereum Foundation advised treating BN254 as insecure. v2
does two things together:

* the pairing curve becomes a **parameter** (`"bls12-381"` is the new default,
  `"bn254"` stays selectable), and
* the **Pedersen hash is removed**, so no elliptic-curve assumption remains
  outside the pairing itself.

## The scheme

Every hash is MiMCSponge over the scalar field Fr of the selected curve, the
same construction as circomlib's `MiMCSponge` (and the hash Tornado already
uses for its tree):

* 2-branch Feistel permutation, 220 rounds, round function `(x + k + c_i)^5`;
* round constants `c_i = keccak256^(i+1)("mimcsponge") mod r`, `c_0 = c_219 = 0`;
* sponge of rate 1: each input is added to the left branch, then permuted; the
  output is the left branch.

The MiMC key `k` is used as a **domain-separation tag**:

| use              | definition                       | k |
|------------------|----------------------------------|---|
| Merkle tree node | `MiMCSponge(left, right)`        | 0 |
| note commitment  | `MiMCSponge(nullifier, secret)`  | 1 |
| nullifier hash   | `MiMCSponge(nullifier)`          | 2 |

`nullifier` and `secret` are random 31-byte integers (below r for every
registered curve). The Merkle zero leaf is `keccak256("tornado") mod r`, and the
zero subtree roots follow from it. Tree nodes use k = 0, so for BN254 the v2 tree
is bit-for-bit the original Tornado tree (same hasher bytecode, same zeros, same
roots).

The withdraw circuit proves the same statement as before, with the same public
inputs in the same order: `root, nullifierHash, recipient, relayer, fee, refund`
(tree height 20). Only the commitment hasher changed: `Pedersen(496)` and
`Pedersen(248)` over `Num2Bits(248)` decompositions became two MiMCSponge
instances with keys 1 and 2. The nullifier and secret are now used as field
elements directly; there is no bit decomposition, and so no aliasing to worry
about.

### Parameter soundness per curve

`tornadopy.mimc.check_parameters` enforces, for every registered curve:

* `gcd(5, r - 1) = 1`, so `x -> x^5` is a permutation of Fr;
* `220 >= 2 * ceil(log_5 r)`, the Feistel-MiMC round bound (algebraic degree
  `5^rounds` must exceed the field size in both branches). BN254 (r ~ 2^253.6)
  and BLS12-381 (r ~ 2^254.9) both need exactly 220.

## Security assumptions

What remains:

* MiMCSponge over Fr behaves as a collision-resistant, one-way hash (an
  algebraic, symmetric-key assumption with no group structure); separating the
  three uses by key relies on the keyed permutations behaving independently;
* the knowledge soundness and zero knowledge of Groth16 over the chosen pairing
  (BLS12-381 by default), plus the trusted setup.

What is gone:

* the discrete log assumption in Baby Jubjub (Pedersen generators), and with it
  any dependence of note security on BN254 other than through the pairing, if
  you still select `"bn254"`.

## Layout

| path | what |
|------|------|
| `src/tornadopy/curves.py` | curve registry (`bn254`, `bls12-381` and their r) |
| `src/tornadopy/mimc.py` | field-generic MiMCSponge, `hash_left_right`, zeros, parameter checks |
| `src/tornadopy/v2.py` | v2 deposits (`create_deposit`), commitment and nullifier hashes, withdraw inputs |
| `src/tornadopy/merkle.py` | `MerkleTree(..., curve=)` (default `bn254` = original behaviour) |
| `circuits/v2/mimcsponge.circom` | shared MiMCSponge templates (constants from `MIMCSPONGE_C()`) |
| `circuits/v2/merkleTree.circom`, `withdraw.circom` | shared, curve-agnostic circuit sources |
| `circuits/v2/mimcsponge_constants_<curve>.circom` | generated constants |
| `circuits/v2/withdraw_<curve>.circom` | generated entry points (`main`) |
| `contracts/v2/MiMCSponge_<curve>_bytecode.json` | generated on-chain hasher |
| `contracts/v2/MerkleTreeWithHistory.vy` | curve-agnostic tree module |
| `script/gen_v2_artifacts.py` | regenerates all generated files from the registry |
| `script/measure_v2_gas.py` | gas comparison against the legacy stack |

Adding a curve: add an entry to `CURVES` in `curves.py`, run
`uv run python script/gen_v2_artifacts.py`, commit the output.

### Compiling the withdraw circuit

The shared `withdraw.circom` has no `main` and no constants. Compile the entry
point for the curve, with the matching prime:

```sh
cd circuits/v2
circom withdraw_bn254.circom     --prime bn128    --r1cs --wasm
circom withdraw_bls12_381.circom --prime bls12381 --r1cs --wasm
```

or in-process with `groth16py.setup_circom(str(tornadopy.v2.withdraw_circuit_path(curve)), [])`
(currently BN254 only).

### On-chain hasher and tree

The hasher is hand-unrolled EVM bytecode generated by `script/gen_v2_artifacts.py`,
following circomlib's `mimcsponge_gencontract.js`. It exposes the existing
`IHasher.MiMCSponge(xL, xR) -> (xL, xR)` with k = 0. For BN254 the generator
reproduces the legacy `contracts/MiMCSponge_bytecode.json` byte for byte. Only the
PUSH32 of r differs between curves: the constants are pushed unreduced, as in
circomlib, and immediately reduced by `ADDMOD r`. Deploy it like the legacy one:

```python
RuntimeBytecodeHandler(str(v2.hasher_bytecode_path(curve)),
                       interface_path="contracts/interfaces/IHasher.vyi").deploy()
```

`contracts/v2/MerkleTreeWithHistory.vy` behaves like the legacy module, with
these differences:

* the constructor is `__init__(_hasher, _levels, _field_size)`;
* `FIELD_SIZE` and `ZERO_VALUE` are public immutables instead of constants;
* the 32 zero subtree roots are computed by calling the hasher in the
  constructor and stored as an immutable array;
* `hashLeftRight` and `zeros` are `view` instead of `pure`.

A Tornado contract consumes it the same way as the legacy module
(`initializes: MerkleTreeWithHistory`, `_insert`, `_is_known_root`).

Gas (titanoboa, execution gas, warm hasher; `uv run python script/measure_v2_gas.py`):

|                  | legacy (bn254) | v2 (bn254) | v2 (bls12-381) |
|------------------|---------------:|-----------:|---------------:|
| hashLeftRight    | 35,640 | 35,709 | 35,709 |
| insert, 20 levels (typical) | 747,651 | 743,483 | 743,483 |
| insert, 20 levels (first)   | 791,554 | 787,354 | 787,354 |
| tree deployment  | 1,263,710 | 2,248,942 | 2,248,942 |

Deployment costs about 1M more gas, because the constructor computes the 31
zero hashes. Inserts are slightly cheaper, because the zeros are read from an
immutable array instead of an if-chain.
