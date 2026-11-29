# EIP-7928 generation and receiving protocol

This preregistered iteration follows issue #62. The unit is a seed paired across systems. Use all six existing four-book uniform seeds (41, 43, 47, 53, 59, 61) at admitted prefixes of 32 and 128 commands. Within each original batch, execute the existing stable cancellation-first canonical order. A separate parent block applies 36 deposits and 96 initial placements to the deployed ExchangeV2 runtime. All systems receive the same CLOB history. On both Reth chains, every transaction uses the same signed legacy bytes, zero attached value, signer, contiguous nonce, one-million gas limit and 2 gwei gas price. Archive the byte strings and complete payloads.

## Three valid full-node paths

Use the pinned Linux x86-64 Reth 2.11.0 release with a fresh database for every seed, size, fork and role. Amsterdam requires a BAL. Osaka uses the same release before BAL activation. Compare Osaka with serial block execution, Amsterdam with default BAL execution, and Amsterdam with serial execution explicitly selected. Both Amsterdam receivers receive identical serialized payload fields. Reth's prewarming and state-root machinery can use BAL information even when the serial executor is selected. This comparison isolates the client execution-path switch within Amsterdam. The full Osaka–Amsterdam difference also includes changed fork gas accounting, system transitions, possible state-root differences, BAL carriage and RPC encoding.

The builder calls Reth's synchronous loopback testing_buildBlockV1 endpoint with explicit signed transactions, a real parent, fixed attributes and an extra-data marker. The handler executes and finalizes a real block, including state root, BAL when active and payload serialization. It bypasses transaction-pool selection, the proposer job deadline and polling. Each receiver executes engine_newPayloadV4 or V5 and returns VALID with the requested block hash. Require one new Reth execution and total-validation histogram observation per payload. Retain internal execution, state-root and postexecution histograms, duration from RPC issue to decoded response, process CPU over the call, RSS before and after and lifetime peak RSS. Builder plus receiver is the sum of these separately measured stages. Fork choice, chain audit, inter-host propagation and consensus agreement are outside that sum.

Each fresh process first adopts the same setup parent. Measure first touch of the workload and an immediate sibling with byte-identical transactions against that parent, changing only one extra-data byte. Measure both siblings before receipt and state audits. This state is distinguished from an OS page-cache flush. Whole-machine physical cold start is outside the design. Capture exact JSON payload length (canonical compact form), binary RLP BAL bytes, account count, storage read/write sets, and verify the RLP Keccak commitment against the independently executed header. Query all ExchangeV2 getter domains and compare to the native oracle. Compare every transaction's status and ordered Trade events including quantities to the oracle.

## Isolated Amsterdam generation

The second experiment uses the exact evm2 source revision in Reth's Cargo.lock. Run the same recovered legacy transaction semantics on identical prehydrated in-memory Amsterdam databases with automatic BAL state recording toggled. Both use the same fixed base fee of 1 gwei and gas limit of 500 million, transaction gas price of 2 gwei, beneficiary and sender. Report elapsed and process CPU across the transaction commit loop, optional canonicalization and RLP/Keccak. Report wall time for each substage. Offline generation excludes block-level system operations, signed-envelope recovery, receipt and state roots, RPC, I/O and consensus. The generation-disabled offline execution supplies an instrumented counterfactual for identical transactions and fork rules. Such an execution cannot be transmitted as a valid Amsterdam block.

Record first and repeat in the same process with separate fresh databases, then discard the databases. Every run must match the complete native receipts, including business rejection reasons, returned fields, fill events and full economic state. Whole-process CPU and RSS include both setups, getter queries, verification output preparation and process startup. Never add those process totals to per-block times.

## Analysis and replication

Randomize the order of paired seeds and sizes, fork pair, core switch and Amsterdam receiver modes. The original uses order seed 7928, the independent repeat 8862. Cache position remains ordered. Use four-CPU affinity and no overlapping research timings, builds or profiling. Compare per-seed paired ratios within the same size/cache position, reporting median and the full six-seed range, and actual distributions in raw data. Treat the second run as a new measurement of the same six inputs on the same host. Avoid pooling the repeated runs as independent seeds or inferring broader network performance. Retain source revisions, binary hashes, affinity, CPU quota, platform, signed input digests and exact validated payloads.

## Reproduction

Use Linux x86-64 and Rust 1.100.1. Obtain Reth v2.11.0 from the release and require executable SHA-256 `4e3aa95116f3556d6d714c5ec823ea4aa7ab7975b7d01451b6275c6808257a64`. Build ExchangeV2 and the native scheduling oracle as in the v2 EVM guide. Use the pinned Python Ethereum stack. Build the core executable and set `CORE`, `RETH`, `COMPILED` and `NATIVE` to the resulting paths.

```sh
python3 -m venv /tmp/clob-bal-venv
/tmp/clob-bal-venv/bin/pip install -r experiments/parallel-evm/bal-requirements.txt
export CARGO_TARGET_DIR=/tmp/clob-bal-build
experiments/iteration2/bal/build-core.sh /tmp/clob-bal-evm2
CORE="$CARGO_TARGET_DIR/release/examples/clob_bal"
taskset -c 0-3 /tmp/clob-bal-venv/bin/python experiments/iteration2/bal/run.py \
  --reth "$RETH" --core "$CORE" --compiled "$COMPILED" --native "$NATIVE" \
  --order 7928 --out /tmp/bal-original
```

Select an unused output directory and use the second order seed for independent replication. [Reth pinned testing builder](https://github.com/paradigmxyz/reth/blob/b9abbcc1b982755baa9021e6874e2e58936ca65f/crates/rpc/rpc/src/testing.rs) · [Reth payload validation paths](https://github.com/paradigmxyz/reth/blob/b9abbcc1b982755baa9021e6874e2e58936ca65f/crates/engine/tree/src/tree/payload_validator.rs) · [evm2 source](https://github.com/DaniPopes/evm2/tree/66687c18b34d3bdbb899f5eb7605070615c03475) · [ExchangeV2](evm-markets.md)
