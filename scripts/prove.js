#!/usr/bin/env node
// Withdrawal proof generator for tornadopy.
//
// Reads a circuit-input JSON file (argv[2]) and writes the Solidity proof bytes
// (websnark `toSolidityInput`, already packed as the Verifier's
// `abi.decode(proof,(uint256[8]))`) to stdout.
//
// Uses the circuit + proving key produced by `npm run build:circuit` or
// `tornado-cli download`. This is the Tornado-native prover; the legacy snarkjs
// 0.1.x CLI does not run on modern Node, so proving is delegated here.
//
// INTERIM: this is the only remaining JavaScript in the withdrawal path. It stays
// until groth16py can generate proofs for the existing (legacy) deployed verifier
// (legacy proving-key import + a circom-1 witness pathway) — see
// docs/groth16py-integration-requirements.md. Verification already runs in Python
// via groth16py (src/tornadopy/proof.py::_verify_proof_locally).
const fs = require('fs')
const path = require('path')
const buildGroth16 = require('websnark/src/groth16')
const websnarkUtils = require('websnark/src/utils')
const { bigInt } = require('snarkjs')

const ROOT = path.join(__dirname, '..')
const CIRCUIT = process.env.TORNADO_CIRCUIT || path.join(ROOT, 'build/circuits/withdraw.json')
const PROVING_KEY =
  process.env.TORNADO_PROVING_KEY_BIN || path.join(ROOT, 'build/circuits/withdraw_proving_key.bin')

async function main() {
  const inputPath = process.argv[2]
  if (!inputPath) {
    console.error('usage: node prove.js <input.json>')
    process.exit(2)
  }

  const raw = JSON.parse(fs.readFileSync(inputPath, 'utf8'))
  const circuit = JSON.parse(fs.readFileSync(CIRCUIT, 'utf8'))
  const provingKey = fs.readFileSync(PROVING_KEY).buffer
  const groth16 = await buildGroth16()

  const input = {}
  for (const k of ['root', 'nullifierHash', 'recipient', 'relayer', 'fee', 'refund', 'nullifier', 'secret']) {
    input[k] = bigInt(raw[k])
  }
  input.pathElements = raw.pathElements.map((x) => bigInt(x))
  input.pathIndices = raw.pathIndices

  const proofData = await websnarkUtils.genWitnessAndProve(groth16, input, circuit, provingKey)
  const { proof } = websnarkUtils.toSolidityInput(proofData)
  process.stdout.write(proof)
  process.exit(0)
}

main().catch((e) => {
  console.error(e)
  process.exit(1)
})
