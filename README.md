# Tornado Cash Privacy Solution _(re-imagined in `python` + `vyper`)_

A faithful re-implementation of Tornado Cash as a **pure Python + Vyper** stack — no Node, no
Solidity, no Foundry. The contracts are [Vyper](https://vyperlang.org), managed and deployed with
[moccasin](https://cyfrin.github.io/moccasin/) + [titanoboa](https://github.com/vyperlang/titanoboa)
(`boa`), and all zkSNARK proving/verifying runs through
[groth16py](https://github.com/luksgrin/groth16py) (an arkworks-backed BN254 Groth16 library, pure
Rust). The Python client `tornadopy` ties it together.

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

**Audits** (by [ABDK Consulting](https://www.abdk.consulting)):
- [Cryptographic review](https://tornado.cash/audits/TornadoCash_cryptographic_review_ABDK.pdf)
- [Smart contract audit](https://tornado.cash/audits/TornadoCash_contract_audit_ABDK.pdf)
- [Zk-SNARK circuits audit](https://tornado.cash/audits/TornadoCash_circuit_audit_ABDK.pdf)

</details>

Tornado Cash has been a controversial project due to its privacy-preserving nature. Its history is
deeply rooted in the history of Ethereum, as it implemented a practical application of zk-SNARKs
before they were a household name. This repository re-imagines it as a modern, Node-free codebase for
study.

> [!WARNING]
> This project depends on a contract instance implementing the MiMCSponge hash, which (for the sake
> of optimization) was not written in a high-level language and hence can't be recompiled from
> source. We rely on the
> [on-chain runtime bytecode](https://etherscan.io/address/0x83584f83f26af4edda9cbe8c730bc87c364b28fe#code)
> saved in `contracts/MiMCSponge_bytecode.json`, wrapped with a manually-crafted init-code so it can
> be deployed with `boa` (see `script/runtime_bytecode_handler.py`).

## The stack

- **[uv](https://docs.astral.sh/uv/)** — Python environment & packaging; installs everything below.
- **[Vyper](https://vyperlang.org)** — the contracts, in `contracts/` (`MerkleTreeWithHistory.vy`,
  `Tornado.vy`, `ETHTornado.vy`, `ERC20Tornado.vy`, `Verifier.vy`, and the `IHasher.vyi` interface).
- **[moccasin](https://cyfrin.github.io/moccasin/)** + **[titanoboa](https://github.com/vyperlang/titanoboa)** —
  compile, deploy and interact with the contracts (an in-process EVM; no external node needed).
- **[groth16py](https://github.com/luksgrin/groth16py)** — arkworks-backed BN254 Groth16 used for
  withdrawal **proof generation and verification**, and to emit the on-chain Vyper `Verifier` from a
  verifying key.
- **[tornadopy](src/tornadopy)** — the Python client, exposing `tornado-cli` / `tornado-demo`.

## Setup

```bash
uv sync   # Python environment + tornadopy + vyper + moccasin + boa + groth16py
```

> [!NOTE]
> `groth16py` is a published PyPI dependency (arkworks-backed BN254 Groth16). `uv sync` installs it
> from PyPI — prebuilt `abi3` wheels cover macOS, Linux and Windows, so no Rust toolchain is needed.

> [!NOTE]
> The compiled circuit and trusted-setup keys — `build/circuits/withdraw.json`,
> `withdraw_proving_key.bin`, `withdraw_verification_key.json` — are the **original** Tornado Cash
> artifacts, committed to the repo. `groth16py` consumes them directly (`import_websnark_pk` +
> `prove_legacy`) to prove against, and verify with, the deployed `Verifier`. Regenerating them is
> intentionally avoided: a fresh setup would produce a different `Verifier`. Run `uv run
> tornado-download` to re-fetch them from the `tornado-core` release if needed.

## Compile

```bash
uv run mox compile     # compiles contracts/*.vy into out/
```

## Quick demo (no chain)

The fastest way to see the whole pipeline — deploy a fresh stack, deposit, prove, withdraw — entirely
in-process via `boa`:

```bash
uv run tornado-demo          # standalone deposit → withdraw round trip
uv run tornado-cli test      # the same, as a CLI command
```

Both deploy the MiMCSponge hasher, the Groth16 `Verifier` and an ETH Tornado, deposit one note, then
prove and withdraw it to a fresh recipient — no external node required.

## Deploy

`script/deploy.py` deploys the full set — MiMCSponge hasher, `Verifier`, four ETH instances
(0.1/1/10/100 ETH) and four DAI ERC20 instances (1/10/100/1000 DAI):

```bash
uv run mox run deploy                    # local in-process (pyevm)
uv run mox run deploy --network <name>   # a configured network (see moccasin.toml / .env)
```

Networks and accounts are configured through moccasin (`[tool.moccasin.*]` in `pyproject.toml` and
the RPC/keys in `.env` — copy `.env.example` to `.env`).

## Interacting with Tornado instances

The client is the Python package `tornadopy` (in `src/tornadopy`), exposed as `tornado-cli`. All
chain interaction goes through `boa`; proof generation and verification run entirely through
`groth16py`. The global `-r/--rpc` option must precede the subcommand.

```bash
uv run tornado-cli --help
```

For a live network, set `PRIVATE_KEY` in `.env` and pass `-r/--rpc`. Instance addresses are resolved
from `deployments.json` (write your own deployed addresses there, keyed by `netId<id>`) or from the
canonical mainnet addresses baked into `tornadopy.config`.

### Depositing into Tornado

```bash
uv run tornado-cli -r <RPC_URL> deposit eth <DENOMINATION>
```

creates a deposit of `<DENOMINATION>` ETH and prints the corresponding note:

```
Your note: tornado-eth-0.1-1-0x0d9805de030395ab9cc06ee6e7979fdfd458d7fe82f7245d98027f82bb1f2f58...
Tornado ETH balance is 0
Sender account ETH balance is 100
Amount: 0.1
Value: 100000000000000000
Tornado ETH balance is 0.1
Sender account ETH balance is 99.9
Deposit successful!
```

To deposit an ERC20, pass the token address as the currency:

```bash
uv run tornado-cli -r <RPC_URL> deposit <ERC20_ADDRESS> <DENOMINATION>
```

**Record the notes** — they are the only way to withdraw the funds.

### Withdrawing funds from Tornado

For a withdrawal you only need an (unspent) note and a destination address:

```bash
uv run tornado-cli -r <RPC_URL> withdraw "<NOTE>" <DESTINATION_ADDRESS>
```

_To preserve privacy, withdraw to a different address than the one that deposited._

The proof is generated and **verified locally with `groth16py` before submission** (so an invalid
proof fails off-chain instead of reverting on-chain):

```
Getting current state from tornado contract
Generating SNARK proof (groth16py)
Proof verified locally (groth16py)
Submitting withdraw transaction
Done
```

The procedure is identical for ERC20 withdrawals.

### Other commands

- `uv run tornado-cli -r <RPC_URL> balance <ADDRESS> [<ERC20_ADDRESS>]` — check ETH / ERC20 balances.
- `uv run tornado-cli -r <RPC_URL> compliance "<NOTE>"` — show a note's deposit and withdrawal history.
- `uv run tornado-cli test` — automated deposit → withdraw round trip on a fresh in-process stack.
- `uv run tornado-download` — fetch the circuit + keys from the `tornado-core` release.

## Playground

[`playground/tornado_playground.ipynb`](playground/tornado_playground.ipynb) is an end-to-end tour:
**Part 1** forks mainnet with `boa.fork` and deposits into the *real* 1 ETH pool; **Part 2** deploys
your own ETH + ERC20 instances and runs deposit→withdraw against them; **Part 3** regenerates the
circuit from circom-1 source (`groth16py.compile_legacy`, pure Rust) and proves the closed cycle. Run
it with:

```bash
uv run --with jupyterlab --with ipykernel jupyter lab
```

## Credits

Special thanks to the original Tornado Cash authors and to @jbaylina for
[Circom](https://github.com/iden3/circom). This project re-implements the protocol in Python + Vyper
for educational purposes.
