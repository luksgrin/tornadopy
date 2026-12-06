# tornadopy v2: design

tornadopy is an educational re-implementation of Tornado Cash. It is not audited and must not be
used with real funds. This document describes the v2 system end to end: why it exists, the hash
layer, the circuit, the trusted setup, the proof encoding and verifier, the contracts, the client,
and what it does and does not assume.

## Why

The original Tornado Cash stack (and this project up to the `original-bn254-version` release) is
tied to BN254 at three levels:

1. Groth16 proofs over the BN254 pairing;
2. note commitments and nullifier hashes computed with a **Pedersen hash on Baby Jubjub**, a twisted
   Edwards curve defined over BN254's scalar field. Its collision resistance rests on the
   elliptic-curve discrete log problem in Baby Jubjub's ~251-bit subgroup;
3. a MiMCSponge Merkle tree over BN254's scalar field.

On 2026-12-06 the Ethereum Foundation advised that BN254 "should now be treated as insecure,
including against classical, non-quantum attackers"
([advisory](https://blog.ethereum.org/2026/12/06/bn254-security-warning)). The advisory publishes no
attack and no revised security level. v2 does two things together:

* the pairing curve becomes a **parameter** (`"bls12-381"` is the default, `"bn254"` stays
  selectable through the same code path), and
* the **Pedersen hash is removed**, so no elliptic-curve assumption remains outside the pairing
  itself.

## Overview

```
 deposit:   note = (nullifier, secret)            random 31-byte integers
            commitment = MiMCSponge_k1(nullifier, secret)  over Fr(curve)
            ETHTornado.deposit(commitment)  -> inserted in the on-chain MiMC tree (k = 0)

 withdraw:  rebuild the tree from Deposit events (Python, same hash)
            witness: nullifier, secret, Merkle path
            public:  root, nullifierHash = MiMCSponge_k2(nullifier), recipient, relayer, fee, refund
            proof = groth16py.prove(pk_curve, witness)        512 bytes (BLS12-381) / 256 (BN254)
            ETHTornado.withdraw(proof, root, nullifierHash, recipient, relayer, fee, refund)
              -> known root? unspent? inputs < r? Verifier.verifyProof(proof, inputs)? -> pay out
```

Everything that depends on the curve is selected by one id (`--curve` / `TORNADO_CURVE`, default
`bls12-381`): the field r of the hashes and the tree, the circuit entry point, the hasher bytecode,
the setup and its emitted verifier, and the note string.

## Hash layer

Every hash is MiMCSponge over the scalar field Fr of the selected curve, the same construction as
circomlib's `MiMCSponge` (and the hash Tornado already uses for its tree):

* 2-branch Feistel permutation, 220 rounds, round function `(x + k + c_i)^5`;
* round constants `c_i = keccak256^(i+1)("mimcsponge") mod r`, `c_0 = c_219 = 0`;
* sponge of rate 1: each input is added to the left branch, then permuted; the output is the left
  branch.

The MiMC key `k` is used as a **domain-separation tag**:

| use              | definition                       | k |
|------------------|----------------------------------|---|
| Merkle tree node | `MiMCSponge(left, right)`        | 0 |
| note commitment  | `MiMCSponge(nullifier, secret)`  | 1 |
| nullifier hash   | `MiMCSponge(nullifier)`          | 2 |

`nullifier` and `secret` are random 31-byte integers (below r for every registered curve). The
Merkle zero leaf is `keccak256("tornado") mod r`, and the zero subtree roots follow from it. Tree
nodes use k = 0, so for BN254 the v2 tree is bit-for-bit the original Tornado tree (same hasher
bytecode, same zeros, same roots).

### Parameter soundness per curve

`tornadopy.mimc.check_parameters` enforces, for every registered curve:

* `gcd(5, r - 1) = 1`, so `x -> x^5` is a permutation of Fr;
* `220 >= 2 * ceil(log_5 r)`, the Feistel-MiMC round bound (algebraic degree `5^rounds` must exceed
  the field size in both branches). BN254 (r ~ 2^253.6) and BLS12-381 (r ~ 2^254.9) both need exactly
  220.

## Circuit

`circuits/withdraw.circom` (circom 2) proves the same statement as the original circuit, with the
same public inputs in the same order: `root, nullifierHash, recipient, relayer, fee, refund` (tree
height 20). Only the commitment hasher changed: `Pedersen(496)` and `Pedersen(248)` over
`Num2Bits(248)` decompositions became two MiMCSponge instances with keys 1 and 2. The nullifier and
secret are used as field elements directly; there is no bit decomposition, and so no aliasing to
worry about. `recipient`, `relayer`, `fee` and `refund` take part in no computation; as public inputs
they are bound to the proof, and the original's squaring constraints are kept so they cannot be
optimised away. The circuit uses no circomlib gadget (circomlib's hash and curve gadgets are specific to
BN254's field).

The shared sources have no `main` and no constants. Per curve, `script/gen_v2_artifacts.py`
generates `circuits/mimcsponge_constants_<curve>.circom` and the entry point
`circuits/withdraw_<curve>.circom` (`main`). About 28.4k constraints on either curve.

## Trusted setup

`tornado-setup [--curve C] [--force]` (module `tornadopy.trusted_setup`) runs
`groth16py.setup_circom(circuits/withdraw_<curve>.circom, [], curve=C)`, which compiles the circuit
in-process for that curve's prime and runs a Groth16 setup (about 2 s). It writes to
`build/circuits/<curve>/` (gitignored; `TORNADO_BUILD_DIR` overrides the root):

* `withdraw.pk` (proving key, with the compiled circuit), `withdraw.vk` and `verification_key.json`;
* `Verifier.vy`, emitted by `vk.to_vyper(style="bytes")`, with a header saying it belongs to a
  single-party setup;
* `setup.json`: curve, groth16py version, sha256 of the circuit sources. Artifacts whose hash does
  not match the current sources are regenerated.

The demo, the CLI and the deploy script call `ensure_setup` and run it when needed.

This is a **single-party setup**: the toxic waste is generated on the machine that runs it, and
whoever controls that machine could keep it and forge proofs for the key. It is suitable for
education and testing only. That is why no v2 key, and no verifier bound to a key, is committed: every
user makes their own. A deployment holding value would need a multi-party ceremony (and an audit),
which is out of scope.

## Proof encoding and verifier

| | BLS12-381 | BN254 |
|---|---|---|
| proof | 512 bytes: `A (G1, 128) ‖ B (G2, 256) ‖ C (G1, 128)` | 256 bytes: `uint256[8]` |
| encoding | EIP-2537: each Fp is 64 bytes big-endian (top 16 zero), Fp2 `c0 ‖ c1` | EIP-197 words, Fp2 `(c1, c0)` |
| emitted verifier | `verifyProof(proof: Bytes[512], input: uint256[6]) -> bool` | `verifyProof(proof: Bytes[256], input: uint256[6]) -> bool` |
| precompiles | G1MSM `0x0c`, PAIRING_CHECK `0x0f` (Prague / Pectra) | `ecadd`, `ecmul`, pairing `0x08` |

Both verifiers check that every public input is `< r` and revert otherwise. The BLS12-381 verifier
also reverts on a malformed proof (wrong length, bad encoding, off-curve or out-of-subgroup points)
and returns `False` for a well-formed proof that does not satisfy the pairing equation.

Off-chain, `groth16py.Verifier(vk).verify(proof, public_inputs)` checks the same equation;
`tornadopy.proof` runs it before anything is submitted, and turns `groth16py.WitnessError` (inputs
that do not satisfy the circuit) into a `ProofError` with a readable message.

## Contracts

`contracts/` holds the v2 contracts:

* `MerkleTreeWithHistory.vy`: the curve-agnostic tree module (below);
* `Tornado.vy`: the base module (nullifier and commitment tracking, root history, events);
* `ETHTornado.vy` / `ERC20Tornado.vy`: the concrete instances (payout, fee, refund, relayer);
* `interfaces/IHasher.vyi`, `interfaces/IVerifier.vyi`;
* `MiMCSponge_<curve>_bytecode.json`: the generated on-chain hasher per curve.

Constructors:

```python
ETHTornado(_verifier, _hasher, _denomination, _merkleTreeHeight, _fieldSize)
ERC20Tornado(_verifier, _hasher, _denomination, _merkleTreeHeight, _fieldSize, _token)
```

`_fieldSize` is the curve's r; it must match the hasher (the tree computes its zeros with it at
deployment). `tornadopy.stack` passes the right values for a curve.

Behaviour is the original one (deposit: commitment not seen, insert, take the denomination, emit
`Deposit`; withdraw: fee ≤ denomination, nullifier unspent, root in the 30-root history, proof
valid, mark spent, pay recipient and relayer, forward the refund for ERC20, emit `Withdrawal`), with
two changes:

* **one verifier interface for both curves.** `IVerifier.verifyProof` takes `proof: Bytes[512]`.
  Its ABI signature is `verifyProof(bytes,uint256[6])` for either emitted verifier, so the selector
  is the same; the bound only limits what the caller may pass, and a 256-byte BN254 proof fits (the
  test suite runs the full flow on both curves through the same `ETHTornado.vy`);
* **field-element checks in the contract.** Before calling the verifier, `Tornado.vy` requires every
  public input to be `< r` (`"Public input is not a field element"`). The one that matters is the
  nullifier hash: if a verifier reduced inputs mod r, `nullifierHash + r` would verify with the same
  proof and spend the note twice. The emitted verifiers already reject such inputs; the contract does
  not rely on it. The root is compared with the stored history (all `< r`), addresses are 160-bit,
  and `fee ≤ denomination`; they are checked anyway, as is `refund`.

### On-chain hasher and tree

The hasher is hand-unrolled EVM bytecode generated by `script/gen_v2_artifacts.py`, following
circomlib's `mimcsponge_gencontract.js`. It exposes `IHasher.MiMCSponge(xL, xR) -> (xL, xR)` with
k = 0. For BN254 the generator reproduces the legacy `contracts/legacy/MiMCSponge_bytecode.json`
byte for byte. Only the PUSH32 of r differs between curves: the constants are pushed unreduced, as in
circomlib, and immediately reduced by `ADDMOD r`.

`contracts/MerkleTreeWithHistory.vy` behaves like the legacy module, with these differences:

* the constructor is `__init__(_hasher, _levels, _field_size)`;
* `FIELD_SIZE` and `ZERO_VALUE` are public immutables instead of constants;
* the 32 zero subtree roots are computed by calling the hasher in the constructor and stored as an
  immutable array;
* `hashLeftRight` and `zeros` are `view` instead of `pure`.

### Gas

titanoboa, execution gas (a transaction adds 21,000 plus calldata):

|                                | BLS12-381 | BN254 |
|--------------------------------|----------:|------:|
| `deposit` (first / typical)    | 812,002 / 768,131 | 812,002 / 768,131 |
| `withdraw`, no relayer fee     | 296,508 | 287,678 |
| `withdraw`, with relayer fee   | 330,885 | 322,055 |
| `withdraw` calldata (EIP-2028) | 8,752 | 6,216 |

Tree only (`uv run python script/measure_v2_gas.py`, warm hasher):

|                  | legacy (bn254) | v2 (bn254) | v2 (bls12-381) |
|------------------|---------------:|-----------:|---------------:|
| hashLeftRight    | 35,640 | 35,709 | 35,709 |
| insert, 20 levels (typical) | 747,651 | 743,483 | 743,483 |
| insert, 20 levels (first)   | 791,554 | 787,354 | 787,354 |
| tree deployment  | 1,263,710 | 2,248,942 | 2,248,942 |

Deployment costs about 1M more gas, because the constructor computes the 31 zero hashes. Inserts are
slightly cheaper, because the zeros are read from an immutable array instead of an if-chain.

## Client

* `tornadopy.v2`: deposits (`create_deposit`), commitment and nullifier hashes, `withdraw_inputs`,
  `public_inputs`, circuit and hasher paths;
* `tornadopy.note`: note strings `tornado-v2-<curve>-<currency>-<amount>-<netId>-0x<124 hex>`. The
  payload is the 31-byte LE nullifier and 31-byte LE secret, as in the original notes. Parsing a
  legacy note, a note for another curve than the selected one, or an unknown curve raises
  `NoteError` with what to do instead;
* `tornadopy.proof`: tree reconstruction, proving, local verification, `withdraw_args`;
* `tornadopy.stack`: deploy and bind hasher, verifier and instances for a curve;
* `tornadopy.config`: `deployments.json`, keyed by `netId<chainId>` and curve;
* entry points `tornado-cli` (`--curve`, `TORNADO_CURVE`), `tornado-demo`, `tornado-setup`, and
  `script/deploy.py` (`mox run deploy`).

## Security assumptions

What v2 removed: the discrete log assumption in Baby Jubjub (the Pedersen generators), and with it
any dependence of note security on BN254 other than through the pairing, if you still select
`"bn254"`.

What remains:

* the knowledge soundness and zero knowledge of Groth16 over the chosen pairing, and the trusted
  setup (single-party here; see above);
* MiMCSponge over Fr behaving as a collision-resistant, one-way hash (an algebraic, symmetric-key
  assumption with no group structure); separating the three uses by key relies on the keyed
  permutations behaving independently.

On the choice of curve: before the advisory, published estimates of the security of the pairing
target group were roughly 100 bits for BN254 and roughly 117 to 126 bits for BLS12-381. BLS12-381 is
therefore a larger margin, not a guarantee. It is also a pairing-friendly curve, and the advisory
does not say what the attack on BN254 is or whether it extends to other pairing-friendly curves;
this is why the curve is a parameter. A design that must survive an unpublished attack on
elliptic-curve or pairing discrete logs would need a hash-based proof system (no pairings, no
elliptic curves); that is out of scope for this project.

## Layout

| path | what |
|------|------|
| `src/tornadopy/curves.py` | curve registry (`bn254`, `bls12-381` and their r) |
| `src/tornadopy/mimc.py` | field-generic MiMCSponge, `hash_left_right`, zeros, parameter checks |
| `src/tornadopy/merkle.py` | `MerkleTree(..., curve=)` (default: the v2 default curve) |
| `src/tornadopy/v2.py` | v2 deposits, commitment and nullifier hashes, withdraw inputs |
| `src/tornadopy/{note,proof,stack,config,trusted_setup,paths}.py` | client (see above) |
| `src/tornadopy/{cli,demo}.py` | `tornado-cli`, `tornado-demo` |
| `circuits/mimcsponge.circom`, `merkleTree.circom`, `withdraw.circom` | shared, curve-agnostic circuit sources |
| `circuits/mimcsponge_constants_<curve>.circom`, `withdraw_<curve>.circom` | generated per curve |
| `contracts/*.vy`, `contracts/interfaces/` | v2 contracts and interfaces |
| `contracts/MiMCSponge_<curve>_bytecode.json` | generated on-chain hasher |
| `build/circuits/<curve>/` | `tornado-setup` output (gitignored) |
| `script/gen_v2_artifacts.py` | regenerates all generated files from the registry (`--check` in the tests) |
| `script/deploy.py` | v2 deploy script |
| `script/measure_v2_gas.py` | tree gas against the legacy stack |
| `*/legacy/` | the original BN254 / Pedersen stack (below) |

Adding a curve: add an entry to `CURVES` in `curves.py` (groth16py must support it), run
`uv run python script/gen_v2_artifacts.py`, commit the output.

To compile a circuit by hand instead of through `tornado-setup`:

```sh
cd circuits
circom withdraw_bn254.circom     --prime bn128    --r1cs --wasm
circom withdraw_bls12_381.circom --prime bls12381 --r1cs --wasm
```

## Legacy

The original flow is kept only because it is the only way to talk to the real, deployed Tornado Cash
pools (the playground's Part 1 and `data/tornado_events_1eth.parquet`). BN254 should be treated as
insecure. It is quarantined under names that say so, needs the optional `legacy` extra
(`pedersenpy`), and every entry point prints a one-line warning:

| path | what |
|------|------|
| `contracts/legacy/Legacy*.vy` | original contracts (prefixed so `mox compile`'s flat `out/<Name>.json` does not clash with v2) |
| `contracts/legacy/MiMCSponge_bytecode.json` | original hasher bytecode |
| `circuits/legacy/` | original circom-1 circuit |
| `build/circuits/legacy/` | original circuit and keys (match the deployed verifier) |
| `src/tornadopy/legacy/` | Pedersen crypto, notes, proofs, mainnet config, CLI (`tornado-cli legacy`), demo (`tornado-demo --legacy`) |
| `script/legacy/deploy.py` | original deploy script (`mox run legacy/deploy`) |

The project as it was before v2 is frozen at the `original-bn254-version` git tag / GitHub release.
