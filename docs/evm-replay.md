# Sequential Solidity and native replay

The executable compares the v1 sequential engine with a Solidity CLOB on REVM 19.7.0 (Cancun). Solar v0.3.1 at `a849fe3d14dd46c133efeba197b4838f07c107b5` produces deployment and runtime bytecode for this contract. Solar labels code generation experimental. The exact release archive and Cargo lockfile are pinned. [Solar release](https://github.com/paradigmxyz/solar/releases/tag/v0.3.1)

## Build and verify

Run from the repository root on x86-64 Linux with Python 3, the repository Rust toolchain, curl, sha256sum, tar and gzip. The bootstrap downloads and checks the Solar release archive, compiles the contract, then builds the adapter. The nested Cargo workspace isolates EVM dependencies from native milestone builds.

```bash
experiments/evm/build.sh
python3 experiments/evm/verify.py target/evm-tools/verification.json
```

Choose a new verification report path for each run. The verifier checks the hand-calculated six-command fixture, both archived 10,000-command traces and eight generated edge traces of 120 commands each. It compares every receipt and both full semantic snapshots. Short traces additionally compare snapshots after each command, including rejections. Every archived digest is checked against its original v1 report. The generated cases include integer boundaries, missing accounts, unauthorized cancellation, self-crossing, duplicate IDs and multi-command batches. The generator emits canonical v1 bytes.

```bash
target/evm-build/release/clob-evm edges 41 > target/evm-tools/edge-41.json
target/evm-build/release/clob-evm verify target/evm-tools/compiled.json target/evm-tools/edge-41.json
```

The contract indexes both sides with binary price/sequence heaps and maps each live ID to its heap position. The best order is available in constant time. Insertion and cancellation take logarithmic time. Funding, reservation, matching at maker price, settlement, residual release and serialization follow the v1 specification. EVM transaction rollback discards provisional transfers, fills and ID use on business rejection. Unknown reverts, ABI violations, gas exhaustion and exceptional halts fail the invocation. Successful fills are ordered EVM logs and each successful command echoes its ID. The adapter supplies the absolute trace position and maps the contract's custom error to the v1 rejection.

A read-only projection over all genesis accounts and all IDs in the trace reconstructs balances, orders, consumed IDs, supply and next sequence from Solidity getters. The contract writes only those key domains. The projection additionally uses the immutable market and scale constants defined by v1. The native invariant checker validates the matched reference. The experiment accepts prevalidated owner IDs, a fixed genesis, and one trusted host. The funding and replay entry points are harness interfaces for an in-memory VM.

## Timing boundary

A separate release invocation times one method on one trace. An outer experiment runner pairs those invocations, supplies warm-ups and verifies the reported fingerprints against a successful differential run. Every invocation starts at genesis.

```bash
gzip -dc results/examples/native-smoke/trace-41.json.gz > target/evm-tools/balanced.json
target/evm-build/release/clob-evm native target/evm-tools/compiled.json target/evm-tools/balanced.json
target/evm-build/release/clob-evm evm target/evm-tools/compiled.json target/evm-tools/balanced.json
```

Both methods include in-memory command execution, batch clocks, and construction of equivalent ordered Rust receipts. The EVM additionally encodes calls, processes one prevalidated transaction per command from the same synthetic sender, meters gas, journals/commits VM storage, and decodes successful returns, fill logs or business reverts. It runs without persistence, signature recovery, networking, blockchain rewards or state-root generation. REVM uses zero base fee and gas price, checks gas with a 30-million limit per transaction, and manages the sender account nonce with the optional input nonce unset. The trace batch is the cancellation-ordering and timing boundary. No block gas limit is aggregated across the batch. This comparison measures these two component implementations under their respective call envelopes.

Input, deployment, genesis, post-run hashing and getter calls fall outside the timer. The EVM checks its initial projection against the native initial state before measurement. Wall and process CPU nanoseconds cover the replay. The process high-water RSS in KiB covers startup through the end of replay, including decoded inputs and genesis. The EVM process also retains the native genesis used for its initial-state check, so RSS describes the harness as a whole. Each entry in `batches_ns` measures the commands of one declared batch; CPU clock and batch sampling overhead are included as applicable. Native gas is null. No per-command or client latency follows from these observations.

## Recorded correctness result

At source revision `805a241466913a04876f904e1af81112a1255a89` both implementations agreed on 20,966 ordered receipts across 11 traces. The hand fixture and synthetic rejection cases also agreed after each of 966 commands. All nine business rejection reasons occurred. The Solidity runtime was 2,842 bytes. The two archived 10,000-command traces consumed 1,275,590,280 and 1,060,385,941 total gas, respectively, summed over distinct transactions. Genesis transactions are excluded. [Raw verification report](../results/evm/cancun-differential.json)
