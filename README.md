# clob-rs

A Rust research prototype for a high-performance decentralized central limit order book (CLOB). This repository accompanies the study **Design and Experimental Evaluation of High-Performance Decentralized Limit Order Books**.

A blockchain exchange must do more than match orders quickly: validators must agree on the order of transactions and verify their financial results. This project investigates which execution and consensus choices improve that process, while keeping the matching and settlement rules equivalent.

The `main` branch contains the integrated research implementation, experiment protocols, archived measurements, figures and independent reproduction evidence. It is the starting point for readers and researchers; historical branches record the development of individual experiments.

**Status:** Experimental research prototype. The distributed experiments used four independently keyed validator processes on one shared Linux host. A multi-host live beta is planned, not deployed.

## Research questions and findings

| Research question | Comparison | Main finding |
| --- | --- | --- |
| **RQ1 — Execution runtime** | Native Rust vs. equivalent Solidity/EVM execution | Native execution was approximately 69–85× faster in sequential component replay across four synthetic workload profiles. |
| **RQ2 — Transaction scheduling** | Sequential native execution vs. static, optimistic and dependency-graph scheduling | Scheduler optimizations reduced overhead, but direct sequential execution remained faster than the tested parallel alternatives. |
| **RQ3 — Execution and consensus coordination** | Execution-before-vote vs. asynchronous execution | At 1,024 commands per block, overlapping execution and voting reduced verified p95 latency by factors of 2.29–2.78 and increased verified throughput by 21–25%, including the independent repeat and separate validation seed. Both modes still accumulated backlog. |
| **RQ4 — Consensus implementation** | HotStuff-2-family prototype vs. upstream MonadBFT state machine | At 4.92 offered blocks/s, reducing MonadBFT's vote pace from 300 to 100 ms while retaining the 500 ms base round timeout reduced verified p95 latency from about 7.37 s to 0.84 s (88.6%). The result concerns the tested configurations, not universal protocol superiority. |

Together, the experiments support native sequential matching with execution and consensus voting able to overlap at the validator level. The consensus configuration must also reflect the offered workload and network conditions.

The experiments preserve deterministic price-time matching, cancellation priority, balance and reservation accounting, and ordered receipts. Component throughput is not blockchain throughput. The results do not establish production capacity, general Byzantine liveness, order-fairness or MEV resistance.

See the [complete findings index](docs/experiment-index.md) for measurement boundaries, uncertainty, independent repeats and links to the underlying evidence.

## Quick start

Install Git, [Rust via rustup](https://rustup.rs/) and Python 3. The repository pins Rust 1.100.1 in [rust-toolchain.toml](rust-toolchain.toml).

```sh
git clone https://github.com/sabunjpeg/clob-rs.git
cd clob-rs
cargo test --workspace --locked
cargo run --release --locked -p clob-rs-bench -- --config experiments/native-smoke.json
python3 experiments/verify_examples.py
```

The benchmark generates and replays a seeded workload. Completed runs write their trace, status and report under `results/runs/`. The verifier replays the archived examples and checks input, state and receipt digests. Timing varies by host.

These commands exercise the native component locally; they do not launch a public blockchain. The [native reproduction guide](docs/reproduction.md) covers additional workloads, existing trace replay and extended correctness checks.

## Repository structure

| Path | Purpose |
| --- | --- |
| [`crates/clob-rs-core/`](crates/clob-rs-core/) | Deterministic matching, collateral reservation and settlement |
| [`crates/clob-rs-workload/`](crates/clob-rs-workload/) | Seeded workload generation, canonical traces and fixtures |
| [`crates/clob-rs-bench/`](crates/clob-rs-bench/) | Benchmark runner, replay checks and run reports |
| [`experiments/`](experiments/) | EVM adapters, transaction schedulers, validator implementations and experiment drivers |
| [`results/`](results/) | Archived inputs, raw measurements, signed evidence, figures and independent reproductions |
| [`docs/`](docs/) | Matching specification, experimental protocols and research findings |

Start with the [matching specification](docs/specification.md) and [experimental protocol](docs/experimental-protocol.md) to understand the invariants and measurement methodology.

## Reproduce the research

Choose an experiment below to inspect its evidence, verify archived observations or rerun the measured configuration.

| Research question | Reproduction instructions | Results and evidence |
| --- | --- | --- |
| **RQ1** | [EVM build and verification](docs/evm-replay.md) (x86-64 Linux; pinned Solar and REVM) | [Paired runtime results](results/paired/), [parallel EVM comparisons](results/parallel-evm/), [Reth/EIP-7928 holdouts](results/iteration3/holdout/README.md) |
| **RQ2** | [Scheduler implementation and ablation guide](docs/iteration2/scheduler.md); `cargo test --manifest-path experiments/scheduling/Cargo.toml --locked` | [Scheduler results and independent repeat](results/iteration2/scheduler/), [held-out workloads](results/iteration3/holdout/README.md) |
| **RQ3** | [Four-validator pipeline reproduction](results/iteration2/pipeline/README.md) | [Pipeline measurements and signed audit](results/iteration2/pipeline/), [heavier workloads and retained failure](results/iteration3/heavy/README.md) |
| **RQ4** | [Matched four-validator comparison](results/iteration3/comparison/README.md), [vote-pacing evidence replay](experiments/iteration4/attribution/evidence.md) | [Load and recovery findings](docs/iteration3-findings.md), [consensus timing experiments](results/iteration4/attribution/README.md) |

Some historical reports use **RQ3A** for the execution pipeline and **RQ3B** for the consensus comparison. These correspond to **RQ3** and **RQ4**, respectively, in the paper.

The original measurements ran on an AMD EPYC 9V74 Linux host with four CPU equivalents and 16 GiB of memory. Reproduction of published timings requires the measured source revision, pinned dependencies, workload seeds and comparable hardware. Each experiment's manifest and guide specify its own measurement boundary and build identity. See the [independent reproduction guide](results/reproduction/README.md).

For a stable research snapshot, use commit [`8af4e4d`](https://github.com/sabunjpeg/clob-rs/tree/8af4e4d), which contains the archived experiments and their evidence. Use `main` to browse the integrated repository and current documentation; use the individual measured revisions when rebuilding an experiment.

## Future development — live beta

The next stage is to move from controlled, single-host validator experiments to a **live multi-host beta testnet**. The goal is to evaluate the proposed architecture under real network conditions and continuous order flow, rather than only replaying synthetic traces in a controlled environment.

Planned work:

1. **Distributed validators.** Deploy independently operated validator processes on separate hosts and measure the effect of network latency, bandwidth and regional placement.
2. **Trading interface.** Expose authenticated order placement, cancellation, market data and verified execution results through a minimal client/API using test assets.
3. **Continuous workloads.** Exercise the chain with multiple simulated or beta trading participants, longer measurement windows and varied contention; measure verified throughput, p50/p95/p99 latency, backlog and resource usage.
4. **Fault and recovery testing.** Test node interruptions, leader recovery, network delays and competing proposals; verify financial invariants and signed finality evidence after recovery.
5. **Reproducible public evaluation.** Publish beta deployment instructions, workload generators, configurations and measurements so other researchers can independently evaluate the system.

The beta is a research testnet, not a production exchange or a system for real funds. Its purpose is to test the limits of the current findings and identify the next architectural bottlenecks.

## Research artifact

The repository contains the implementation and experimental evidence accompanying the paper. When reporting or reproducing a result, identify the measured source revision and link to its protocol and archived observations. Contributions that reproduce the experiments, identify limitations or propose further controlled comparisons are welcome.
