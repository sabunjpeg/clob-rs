# clob-rs

`clob-rs` is a research artifact for experimenting how replicated exchanges execute and verify central limit order book (CLOB) trades. It uses a deterministic Rust spot matching engine as a reference for experiments on Solidity/EVM execution, native parallel scheduling, and the interaction between execution and consensus.

## Run locally

Install Git and [Rust via rustup](https://rustup.rs/). The repository pins Rust 1.100.1 in [`rust-toolchain.toml`](rust-toolchain.toml). Install Python 3 to verify the archived examples.

```sh
git clone https://github.com/sabunjpeg/clob-rs.git
cd clob-rs
cargo test --workspace --locked
cargo run --release --locked -p clob-rs-bench -- --config experiments/native-smoke.json
python3 experiments/verify_examples.py
```

The benchmark generates and replays a seeded workload. Each completed run writes its trace, status, and report under `results/runs/`. The verifier replays the archived examples and checks their input, state, and receipt digests. Timing varies with the host. See the [native reproduction guide](docs/reproduction.md) for the cancellation-heavy profile, existing trace replay, and extended correctness checks.

## Find the code and evidence

| Where | What you'll find |
| --- | --- |
| [`crates/clob-rs-core/`](crates/clob-rs-core/) | Sequential reference engine for matching, collateral reservation, and settlement |
| [`crates/clob-rs-workload/`](crates/clob-rs-workload/) | Seeded workload generation, canonical traces, and test fixtures |
| [`crates/clob-rs-bench/`](crates/clob-rs-bench/) | Benchmark runner, replay checks, and run reports |
| [`experiments/`](experiments/) | EVM adapters, scheduler implementations, validator harnesses, and experiment scripts |
| [`results/`](results/) | Archived inputs and observations, figures, and independent reproductions |
| [`docs/`](docs/) | [Matching rules](docs/specification.md), [experimental protocol](docs/experimental-protocol.md), and [findings index](docs/experiment-index.md) |

## Reproduce an experiment

| Research question | How to run or verify it | Where to read the evidence |
| --- | --- | --- |
| **RQ1** · How does native Rust execution compare with Solidity on the EVM? | Follow the [EVM build and verification guide](docs/evm-replay.md) on x86-64 Linux. It builds with pinned Solar and checks receipts and state against native replay. | [Paired runtime results](results/paired/), [parallel EVM comparisons](results/parallel-evm/) and [Reth block access list holdouts](results/iteration3/holdout/README.md) |
| **RQ2** · When does parallel scheduling help a native order book? | Run `cargo test --manifest-path experiments/scheduling/Cargo.toml --locked` for the scheduler workspace. Follow the [ablation guide](docs/iteration2/scheduler.md) to rerun the measured configurations. | [Scheduler results and independent repeat](results/iteration2/scheduler/) and [scheduling holdouts across three fresh seeds](results/iteration3/holdout/README.md) |
| **RQ3A** · How does overlapping execution with consensus affect verified fill latency? | Use the [pipeline reproduction guide](results/iteration2/pipeline/README.md) to verify signed archives or rerun the four-validator trials. | [Baseline measurements and independent audit](results/iteration2/pipeline/) and [heavier workloads, including the stalled trial and held-out run](results/iteration3/heavy/README.md) |
| **RQ3B** · How do HotStuff-family and MonadBFT validators compare when finalizing the same native fills? | Follow the [matched four-validator experiment](results/iteration3/comparison/README.md) or [replay the vote-pacing evidence](experiments/iteration4/attribution/evidence.md). Both deployments ran the same native engine on one cloud host. | [Load and recovery findings](docs/iteration3-findings.md) and [why MonadBFT accumulated a backlog at 4.92 blocks/s](results/iteration4/attribution/README.md) |

For each result, use the linked guide and archive to recover the measured revision, workload, and timing boundary. RQ1 and RQ2 report component replay on synthetic workloads. RQ3A measures when validators can verify fills, including the delay from consensus and application commitments. See the [independent reproduction guide](results/reproduction/README.md) for verification of the runtime and scheduling comparisons.
