# Tornado Cash Privacy Solution _(re-imagined in `python` + `vyper`)_

An educational re-implementation of Tornado Cash as a **pure Python + Vyper** stack: no Node, no
Solidity, no Foundry. The contracts are [Vyper](https://vyperlang.org), managed and deployed with
[moccasin](https://cyfrin.github.io/moccasin/) + [titanoboa](https://github.com/vyperlang/titanoboa)
(`boa`); all zkSNARK setup, proving and verifying runs through
[groth16py](https://github.com/luksgrin/groth16py) (arkworks-backed Groth16, pure Rust). The Python
client `tornadopy` ties it together.

> [!CAUTION]
> **Educational project. It is not audited and must not be used with real funds.** The default
> setup is a single-party trusted setup run on your own machine (see [Trusted setup](#trusted-setup)),
> which is only suitable for education and testing.

<details>
<summary>About Tornado Cash (original protocol)</summary>

Tornado Cash is a non-custodial Ethereum and ERC20 privacy solution based on zkSNARKs. It improves
transaction privacy by breaking the on-chain link between the recipient and destination addresses.
It uses a smart contract that accepts ETH deposits that can be withdrawn by a different address.
Whenever ETH is withdrawn by the new address, there is no way to link the withdrawal to the deposit,
ensuring complete privacy.

To make a deposit a user generates a secret and sends its hash (a *commitment*) along with the
deposit amount to the Tornado smart contract. The contract accepts the deposit and adds the
commitment to its list of deposits.

Later, the user makes a withdrawal by providing a zkSNARK proof that they possess a secret to an
unspent commitment in the contract's list — without revealing which one. The contract checks the
proof and transfers the funds to the withdrawal address. An external observer cannot determine which
deposit the withdrawal came from.

You can read more in [this Medium article](https://medium.com/@tornado.cash/introducing-private-transactions-on-ethereum-now-42ee915babe0).

![image](docs/diagram.png)

**Whitepaper:** [TornadoCash_whitepaper_v1.4.pdf](https://tornado.cash/audits/TornadoCash_whitepaper_v1.4.pdf)

**Audits of the original protocol** (by [ABDK Consulting](https://www.abdk.consulting); they do not
cover this re-implementation):
- [Cryptographic review](https://tornado.cash/audits/TornadoCash_cryptographic_review_ABDK.pdf)
- [Smart contract audit](https://tornado.cash/audits/TornadoCash_contract_audit_ABDK.pdf)
- [Zk-SNARK circuits audit](https://tornado.cash/audits/TornadoCash_circuit_audit_ABDK.pdf)

</details>

Tornado Cash has been a controversial project due to its privacy-preserving nature. Its history is
deeply rooted in the history of Ethereum, as it implemented a practical application of zk-SNARKs
before they were a household name. This repository re-imagines it as a modern, Node-free codebase for
study.

## Why v2: the BN254 advisory

The original Tornado Cash, and this project up to the
[`original-bn254-version`](https://github.com/luksgrin/tornadopy/releases/tag/original-bn254-version)
release, is BN254 at every layer: Groth16 over the BN254 pairing, Pedersen note hashes on Baby
Jubjub (a curve over BN254's scalar field), and a MiMC tree over BN254's scalar field.

On 2026-12-06 the Ethereum Foundation published a
[BN254 security warning](https://blog.ethereum.org/2026/12/06/bn254-security-warning): BN254 "should
now be treated as insecure, including against classical, non-quantum attackers". The advisory gives
no attack details and no revised security level.

v2 responds in two ways:

* **The pairing curve is a parameter.** The default is **BLS12-381**; **BN254** stays selectable
  through the same code path (`--curve bn254` / `TORNADO_CURVE=bn254`), for comparison and testing.
* **The Pedersen hash is removed.** Notes, nullifiers and the Merkle tree all use MiMCSponge over the
  scalar field Fr of the selected curve, domain-separated by the MiMC key. This removes the Baby
  Jubjub discrete-log assumption.

What this does and does not buy:

* Before the advisory, published estimates of the security of the pairing target group were roughly
  100 bits for BN254 and roughly 117 to 126 bits for BLS12-381. BLS12-381 is therefore a larger
  margin, **not a guarantee**: it is also a pairing-friendly curve, and an attack that affects BN254
  may affect it too. That is why the curve is a parameter rather than a constant.
* What remains are the assumptions of the pairing (Groth16 knowledge soundness and zero knowledge over
  the chosen curve, plus the trusted setup) and of MiMCSponge over Fr behaving as a
  collision-resistant, one-way hash.
* A design meant to survive an unpublished attack on elliptic-curve or pairing discrete logs would need
  a hash-based proof system (no pairings, no elliptic curves). That is out of scope for this project.

The details are in [`docs/v2-design.md`](docs/v2-design.md).

## The stack

- **[uv](https://docs.astral.sh/uv/)**: Python environment and packaging; installs everything below.
- **[Vyper](https://vyperlang.org)**: the contracts in `contracts/` (`Tornado.vy`, `ETHTornado.vy`,
  `ERC20Tornado.vy`, `MerkleTreeWithHistory.vy`, the `IHasher.vyi` / `IVerifier.vyi` interfaces, and
  the generated MiMCSponge hasher bytecode per curve). The Groth16 `Verifier.vy` is generated per
  curve by `tornado-setup`.
- **[moccasin](https://cyfrin.github.io/moccasin/)** + **[titanoboa](https://github.com/vyperlang/titanoboa)**:
  compile, deploy and interact with the contracts (an in-process EVM; no external node needed).
- **[groth16py](https://github.com/luksgrin/groth16py)** (0.4): compiles the circom 2 withdraw
  circuit in-process, runs the setup, proves, verifies off-chain, and emits the Vyper verifier (on
  the EIP-2537 BLS12-381 precompiles, or the EIP-196/197 BN254 ones).
- **[tornadopy](src/tornadopy)**: the Python client: `tornado-cli`, `tornado-demo`, `tornado-setup`.

## Setup

```bash
uv sync                  # Python environment + tornadopy + vyper + moccasin + boa + groth16py
uv sync --extra legacy   # also install pedersenpy, only needed for the legacy BN254 flow
```

`groth16py` installs from PyPI as prebuilt `abi3` wheels (macOS, Linux, Windows); no Rust toolchain
is needed. The default install does not include the Pedersen / Baby Jubjub code (`pedersenpy`).

### Choosing the curve

Every command takes `--curve bls12-381|bn254` (or reads `TORNADO_CURVE`); the default is
`bls12-381`.

```bash
uv run tornado-demo                       # BLS12-381
uv run tornado-demo --curve bn254         # BN254, same v2 code path
TORNADO_CURVE=bn254 uv run tornado-demo   # same
```

BLS12-381 verification needs the EIP-2537 precompiles (Prague / Pectra). titanoboa's in-process EVM
has them; a live network must have activated Prague.

## Trusted setup

Groth16 needs a circuit-specific trusted setup. **This repository commits no v2 proving or verifying
key and no key-specific verifier**: a key generated on a developer machine comes with toxic waste
that whoever ran the setup could have kept and used to forge proofs. Instead, every user generates
their own:

```bash
uv run tornado-setup                   # default curve
uv run tornado-setup --curve bn254
uv run tornado-setup --all-curves --force
```

It runs `groth16py.setup_circom` on `circuits/withdraw_<curve>.circom` (a few seconds) and writes to
`build/circuits/<curve>/` (gitignored; override the root with `TORNADO_BUILD_DIR`):

| file | what |
|------|------|
| `withdraw.pk` | proving key (carries the compiled circuit) |
| `withdraw.vk`, `verification_key.json` | verifying key (binary, snarkjs JSON) |
| `Verifier.vy` | the on-chain verifier for this key, emitted by groth16py |
| `setup.json` | curve, groth16py version, hash of the circuit sources |

`tornado-demo`, `tornado-cli` and the deploy script run it automatically when the artifacts are
missing or the circuit changed.

> [!WARNING]
> This is a **single-party setup, suitable for education and testing only**. A deployment holding
> real value would need a multi-party ceremony and an audit, both out of scope here.

## Compile

```bash
uv run mox compile     # compiles contracts/**/*.vy into out/ (v2 and Legacy* contracts)
```

## Quick demo (no chain)

The fastest way to see the whole pipeline (setup if needed, deploy a fresh stack, deposit, prove,
withdraw) entirely in-process via `boa`:

```bash
uv run tornado-demo                 # v2 on BLS12-381
uv run tornado-demo --curve bn254   # v2 on BN254
uv run tornado-cli test             # the same, as a CLI command
```

```
tornadopy v2 demo on bls12-381 (educational, not audited; do not use with real funds)
Sending deposit transaction...
Deposited note: tornado-v2-bls12-381-eth-0.1-1-0xde38946206dcfd31b31ec78966cc5e9530d95c3199...
Getting current state from tornado contract
Generating SNARK proof (groth16py, bls12-381)
Proof verified locally (groth16py)
Sending withdrawal transaction...
Done: recipient 0xd13f0Bd22AFF8176761AEFBfC052a7490bDe268E received 0.1 ETH
Gas (execution, excluding the 21000 base and calldata): deposit 812,002, withdraw 296,508; proof 512 bytes
```

Gas, as measured under titanoboa (execution gas; a transaction adds 21,000 plus calldata):

|                        | BLS12-381 | BN254 |
|------------------------|----------:|------:|
| deposit (first / typical) | 812,002 / 768,131 | 812,002 / 768,131 |
| withdraw, no relayer fee | 296,508 | 287,678 |
| withdraw, with relayer fee | 330,885 | 322,055 |
| withdraw calldata (EIP-2028) | 8,752 | 6,216 |
| proof size | 512 bytes | 256 bytes |

## Deploy

`script/deploy.py` runs the setup if needed and deploys the MiMCSponge hasher for the curve, the
emitted `Verifier`, four ETH instances (0.1 / 1 / 10 / 100 ETH) and, when `TORNADO_ERC20_TOKEN` is
set, four ERC20 instances (1 / 10 / 100 / 1000 tokens):

```bash
uv run mox run deploy                         # in-process (pyevm), bls12-381
TORNADO_CURVE=bn254 uv run mox run deploy     # bn254
uv run mox run deploy --network <name>        # a configured network (see .env / pyproject.toml)
uv run python script/deploy.py --curve bn254  # without moccasin, in-process
```

On a live network the addresses are written to `deployments.json`, keyed by `netId<chainId>` and
curve, where `tornado-cli` looks them up. Networks and accounts are configured through moccasin
(`[tool.moccasin.*]` in `pyproject.toml`, RPC/keys in `.env`; copy `.env.example` to `.env`).

## Interacting with Tornado instances

The client is `tornado-cli`. All chain interaction goes through `boa`; proofs are generated and
verified through `groth16py`. Global options (`-r/--rpc`, `-R/--relayer`, `-q`, `-c/--curve`) must
precede the subcommand.

```bash
uv run tornado-cli --help
```

For a live network, set `PRIVATE_KEY` in `.env` and pass `-r/--rpc`.

### Notes

v2 notes name their scheme and curve:

```
tornado-v2-<curve>-<currency>-<amount>-<netId>-0x<124 hex chars>
tornado-v2-bls12-381-eth-0.1-31337-0x5c1f...
```

The payload is the 31-byte nullifier and 31-byte secret (little-endian), as in the original notes;
the commitment and nullifier hash are recomputed from it over the note's curve. A note made for one
curve is rejected when another curve is selected (`This note is for curve bn254, but the selected
curve is bls12-381. Re-run with --curve bn254`), and original notes (`tornado-eth-0.1-1-0x...`) are
rejected by the v2 commands and accepted only by `tornado-cli legacy`. **Record your notes**: they
are the only way to withdraw.

### Depositing

```bash
uv run tornado-cli -r <RPC_URL> deposit eth 0.1
uv run tornado-cli -r <RPC_URL> --curve bn254 deposit eth 0.1
uv run tornado-cli -r <RPC_URL> deposit <ERC20_ADDRESS> <AMOUNT>
```

### Withdrawing

```bash
uv run tornado-cli -r <RPC_URL> withdraw "<NOTE>" <DESTINATION_ADDRESS>
```

_To preserve privacy, withdraw to a different address than the one that deposited._ The proof is
generated and **verified locally before submission**, so an invalid proof fails off-chain instead of
reverting on-chain; inputs that do not satisfy the circuit are reported as an error instead of a
traceback.

### Other commands

- `tornado-cli balance <ADDRESS> [<ERC20_ADDRESS>]`: ETH / ERC20 balances.
- `tornado-cli compliance "<NOTE>"`: a note's deposit and withdrawal.
- `tornado-cli test`: deposit and withdraw on a fresh in-process stack.
- `tornado-cli setup [--force]`: same as `tornado-setup` for the selected curve.

## Legacy: the original BN254 flow

> [!WARNING]
> BN254 should be treated as insecure (Ethereum Foundation advisory, 2026-12-06). The legacy flow is
> kept **only** because it is the only way to interact with the real, deployed Tornado Cash pools,
> for historical and educational reasons. Every legacy command prints a warning first.

The original stack is quarantined under `legacy` paths and needs the optional extra
(`uv sync --extra legacy`):

| | |
|---|---|
| `contracts/legacy/Legacy*.vy`, `contracts/legacy/MiMCSponge_bytecode.json` | the original contracts (ABI-compatible with the mainnet ones) |
| `circuits/legacy/` | the original circom-1 circuit |
| `build/circuits/legacy/` | the original Tornado circuit and keys (committed; they match the deployed verifier) |
| `src/tornadopy/legacy/` | Pedersen crypto, legacy notes, proofs, config (canonical mainnet addresses), CLI, demo |
| `script/legacy/deploy.py` | the original deploy script (`uv run mox run legacy/deploy`) |

```bash
uv run tornado-demo --legacy
uv run tornado-cli legacy test
uv run tornado-cli legacy -r <RPC_URL> deposit eth 1
uv run tornado-cli legacy -r <RPC_URL> withdraw "tornado-eth-1-1-0x..." <DESTINATION_ADDRESS>
uv run tornado-cli legacy download   # re-fetch the original keys into build/circuits/legacy
```

The project as it was before v2 is frozen at the
[`original-bn254-version`](https://github.com/luksgrin/tornadopy/releases/tag/original-bn254-version)
release.

## Playground

[`playground/tornado_playground.ipynb`](playground/tornado_playground.ipynb) is an end-to-end tour.
**Part 1** (legacy, BN254) forks mainnet with `boa.fork` and deposits into the *real* 1 ETH pool;
**Part 2** (v2) deploys your own ETH and ERC20 instances on BLS12-381 with the deploy script and runs
deposit and withdraw against them; **Part 3** (v2) looks at the circuit, the setup and the emitted
verifier, and switches to BN254 through the same code path. Run it with:

```bash
uv sync --extra legacy   # Part 1 only
uv run --with jupyterlab --with ipykernel jupyter lab
```

## Tests

```bash
uv sync --extra legacy
uv run pytest
```

The suite runs a full setup / deploy / deposit / withdraw flow on both curves under titanoboa, the
failure cases (double spend, tampered public inputs, unknown root, aliased nullifier hash), note
parsing, the CLI and the legacy demo.

## Credits

Special thanks to the original Tornado Cash authors and to @jbaylina for
[Circom](https://github.com/iden3/circom). This project re-implements the protocol in Python + Vyper
for educational purposes.
