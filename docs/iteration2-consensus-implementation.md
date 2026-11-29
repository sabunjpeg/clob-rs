# Running the fixed-body validator prototype

The validator overlay targets the upstream Rust QUIC prototype at `9c0694bae302c062609e425436fad4cf710b7fd7`. The independent design review covers the finite, manifest-constrained application described in [the application design](iteration2-consensus-design.md). Each process runs the Rust matching engine locally. A submitted input is the exact byte string published into that validator’s inbox. It is possible to know a future digest before the corresponding bytes have been supplied.

## Build

Build the release native evaluator from the research checkout containing `experiments/consensus/native-evaluator`. The Rust 1.79 toolchain builds the upstream consensus client and its original locked dependency graph. The build uses a native C toolchain and the Protobuf compiler bundled by `prost-build` on this Linux host. The script creates a fresh upstream checkout, applies the committed patch, overlays the application module, builds the validator and runs the generated admission test. Historical debug evidence uses the same code with `CLOB_BUILD_PROFILE=dev`. Use an absolute new directory for the build.

```sh
cargo build --manifest-path experiments/consensus/native-evaluator/Cargo.toml --locked --release -j1
LIB=$(realpath experiments/consensus/native-evaluator/target/release/libclob_pipeline_eval.so)
experiments/iteration2/consensus/build.sh /tmp/clob-validator-build "$LIB"
```

The driver accepts the validator path and library path. When launching directly, set `LD_LIBRARY_PATH` to the library’s directory. Each process requires its own database and application directory, the same manifest bytes, and a mode of `gated` or `overlap`. `CLOB_EXEC_DELAY_US` defaults to zero. The correctness qualifier injects the same 75 ms delay on each native worker in both modes to demonstrate the vote/execute boundary and bounded backlog. A run with injected delay is a mechanism test.

## Validation and durable evidence

The incoming proposal handler authenticates the proposer, checks current view/ancestry eligibility, verifies attached certificates and recomputes the candidate block ID. It checks eligibility again under the state mutex before signing. The aggregator authenticates every vote and checks parent and view on both sides of application admission. Synchronization validates signed certificates and application IDs before updating consensus. The proposer builds the committed header without holding the consensus mutex and rechecks its current candidate before signing. App execution is provisional. A candidate may become stale while execution is in progress. Reuse across views depends on the independently reproducible ID of the sole admissible body at that height.

The backend materializes a parent/child QC witness in SQLite in the same transaction as the commit watermark and certificates. A later vote can leave the process only after its view is durable. The event recorder checks both signatures in a witness, the parent ID, adjacent heights, and consecutive views. This establishes the root of a contiguous application prefix. Earlier heights in that prefix may themselves span skipped views. `verified` for workload height H requires that a durably ordered descendant at H+3 binds H’s exact ID, state root and ordered receipt root. Every reported fill count comes from the locally executed native receipts. Restart checks persisted genesis, every prior certificate and body, continuity and the durable commit witness before network participation. The independent verifier can recompute commitments and check the recorded QCs directly from the four public SQLite snapshots and roster.

Per-node JSON lines carry Linux monotonic nanoseconds. `admitted` records the number of uncompleted admitted heights. `vote_dispatch` records the sender’s locally executed frontier at the durable dispatch boundary. `body_stalled` records the first missing or rejected bytes at a height, and again if the reason changes. `ready` follows startup reconstruction. The telemetry and all SQLite files are local, trusted instrumentation. Independent certificate verification is possible offline. This run does not implement a remotely fetching light client.

## Correctness qualification

Generate the eighteen-height filled trace using the common controller. Run each mode in a fresh output directory. The script waits for missing bytes and a mismatched body digest to block progress, then releases the right bytes. It kills process 3 after all four independently verify block 2, waits for the three survivors to verify block 8 from newly released bytes, and restarts process 3 from its original disk. All four must verify every filled block through 18. Measured load uses the separately frozen controller plan.

```sh
CONTROLLER=experiments/iteration2/pipeline
python3 -B "$CONTROLLER/workload.py" /tmp/clob-gate-input --seed 347 --heights 18 --batch-size 8
for mode in gated overlap; do
  python3 -B experiments/iteration2/consensus/qualify.py /tmp/clob-validator-build/clob-quic-validator \
    "$LIB" "$CONTROLLER" /tmp/clob-gate-input "/tmp/clob-gate-$mode" "$mode"
done
```

This experiment restricts each height to one body whose digest was fixed in advance. It measures neither general payload dissemination nor rollback across divergent admissible application states. Loopback networking, SQLite writes, BLS verification, per-validator instrumentation, native state hashing, the shared host, and controller delivery all contribute to end-to-end results.
