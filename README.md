# clob-rs

A trading-focused Layer 1 blockchain in development, built in Rust around a native central limit order book (CLOB).

[Architecture](#architecture) · [Getting started](#getting-started) · [Development status](#development-status) · [Roadmap](#roadmap) · [Research](#research)

## Overview

clob-rs is designed to make order placement, cancellation, matching and settlement part of the blockchain's replicated state transition. Rather than implementing the exchange entirely as smart contracts or relying on an external matching engine, validators execute the order book directly.

The project aims to combine low-cost native execution with efficient Byzantine fault-tolerant consensus, while preserving deterministic financial outcomes across validators.

## Goals

- **Native trading execution.** Minimize the cost of order-book operations without compromising price-time priority or accounting correctness.
- **Low-latency verification.** Allow execution and consensus to overlap when beneficial, while explicitly verifying execution results.
- **Modular architecture.** Keep the matching engine, execution pipeline, consensus integration and benchmarking tools independently testable.
- **Reproducible performance.** Measure architectural choices against equivalent workloads and retain the raw evidence, including negative results.

## Architecture

The native engine is shared across the validator experiments. Consensus orders blocks; the execution pipeline applies their trading commands; subsequent signed blocks authenticate earlier execution commitments.

```mermaid
flowchart TD
    A[Trading commands] --> B[Block admission and validation]
    B --> C[Consensus: proposal and voting]
    B --> D[Execution pipeline]
    D --> E[Native CLOB: matching and settlement]
    E --> F[State and receipt commitments]
    C --> G[Ordered blocks]
    F --> H[Delayed commitment verification]
    G --> H
    H --> I[Verified execution results]
```

The diagram describes the experimental asynchronous execution path. Voting may overlap current-block execution after admission and validation of the required earlier commitment. A result for block H is verified against a finalized carrier at H+3 in the tested design.

| Component | Implementation |
| --- | --- |
| Native execution | Deterministic Rust spot matching, reservations, balances and settlement; integer ticks and lots, cancellation-first batches and price-time priority. |
| Execution pipeline | Sequential native execution with bounded outstanding work; execution-before-vote and asynchronous execution modes for comparison. |
| Consensus | HotStuff-2-family validator prototype and an adapter hosting the upstream MonadBFT state machine. |
| Persistence and verification | Per-validator durable histories in the experiment harnesses, signed quorum evidence, canonical state and ordered receipt commitments. |

See the [matching specification](docs/specification.md), [execution and consensus design](docs/iteration2-consensus-design.md) and [validator implementation guide](docs/iteration2-consensus-implementation.md).

## Development status

| Capability | Status |
| --- | --- |
| Native spot order book and deterministic settlement | Implemented and tested |
| Cross-runtime execution and native scheduler benchmarks | Implemented and independently reproduced |
| Asynchronous execution with delayed commitments | Evaluated in four-validator experiments |
| HotStuff-family and MonadBFT consensus integrations | Evaluated in four-validator experiments |
| Multi-host devnet and general competing payloads | Planned |
| Public trading API, node synchronization and live beta | Planned |

The current validators are experimental integrations with a fixed-body-per-height workload. The distributed measurements use four independently keyed processes on a single shared host. There is no public network, production node release or real-funds deployment yet. EVM execution is a comparison baseline, not an integrated general-purpose smart contract layer.

## Getting started

### Build and test

Install Git, [Rust via rustup](https://rustup.rs/) and Python 3. The repository pins Rust 1.100.1 in [rust-toolchain.toml](rust-toolchain.toml).

```sh
git clone https://github.com/sabunjpeg/clob-rs.git
cd clob-rs
cargo build --workspace --locked --release
cargo test --workspace --locked
```

### Run the native engine

Generate and replay a seeded trading workload:

```sh
cargo run --release --locked -p clob-rs-bench -- --config experiments/native-smoke.json
python3 experiments/verify_examples.py
```

Each completed benchmark writes its trace, status and report to `results/runs/`. The verifier checks the archived inputs, canonical state and ordered receipts. See the [native reproduction guide](docs/reproduction.md) for more workloads and correctness checks.

### Run local validators

The two experimental validator integrations can be built and run on Linux using their respective pinned dependencies and documented harnesses.

| Integration | Instructions |
| --- | --- |
| HotStuff-family | [Build and qualify four local QUIC validators](docs/iteration2-consensus-implementation.md) |
| MonadBFT | [Build and qualify four local MonadBFT validator processes](experiments/iteration3/monad-consensus/README.md) |
| Matched comparison | [Run and verify the four-validator comparison](results/iteration3/comparison/README.md) |

These are local experiments, not commands for joining a public network. Standalone node packaging, genesis configuration and public RPC instructions will be added as the devnet is developed.

## Project layout

| Path | Description |
| --- | --- |
| [`crates/clob-rs-core/`](crates/clob-rs-core/) | Native matching and settlement engine |
| [`crates/clob-rs-workload/`](crates/clob-rs-workload/) | Seeded order flow, canonical traces and test fixtures |
| [`crates/clob-rs-bench/`](crates/clob-rs-bench/) | Benchmark and replay tooling |
| [`experiments/consensus/`](experiments/consensus/) | Native evaluator and consensus integration support |
| [`experiments/iteration2/consensus/`](experiments/iteration2/consensus/) | HotStuff-family validator integration |
| [`experiments/iteration3/monad-consensus/`](experiments/iteration3/monad-consensus/) | MonadBFT integration |
| [`experiments/evm/`](experiments/evm/) · [`experiments/scheduling/`](experiments/scheduling/) | Execution and scheduling comparisons |
| [`experiments/`](experiments/) · [`results/`](results/) | Experiment drivers, protocols, raw measurements and verification evidence |
| [`docs/`](docs/) | Specifications, development guides and research findings |

## Roadmap

The next development milestone is a live beta testnet where traders, market makers and researchers can interact with the chain using test assets.

### 1. Devnet

- Package a reproducible node build with genesis and validator configuration.
- Extend the fixed-body research prototype to authenticated transaction admission and general competing proposals.
- Establish multi-host peer networking, persistent state, restart recovery and node synchronization.
- Qualify the consensus and execution pipeline under network delay, interruptions and leader changes.

### 2. Live beta testnet

- Operate validators across separate hosts and evaluate consensus configuration under real network conditions.
- Expose order placement, cancellation, balances, order books, fills and verified execution status through a trading API.
- Provide a minimal client and test-asset funding flow so participants can run strategies and submit continuous order flow.
- Measure verified throughput, latency distributions, backlog, resource usage and recovery under live workloads.
- Publish deployment instructions, configurations, measurements and known limitations.

### 3. Towards production

Production readiness would require further protocol qualification, security review, adversarial and long-duration testing, and a design for validator participation and network operation. No mainnet date or production guarantees are announced.

## Research

The project builds on the experimental study *Design and Experimental Evaluation of High-Performance Decentralized Limit Order Books*. The paper investigates four architectural questions that inform the chain's development.

| Experiment | Selected result | Reproduce |
| --- | --- | --- |
| **RQ1 — Native vs. EVM execution** | Native sequential replay was 69–85× faster across four synthetic workload profiles. | [EVM guide](docs/evm-replay.md) · [Results](results/paired/) · [Parallel EVM](results/parallel-evm/) |
| **RQ2 — Native transaction scheduling** | Coordination costs outweighed the tested parallel scheduling benefits; direct sequential execution remained the strongest general baseline. | [Scheduler guide](docs/iteration2/scheduler.md) · [Results](results/iteration2/scheduler/) · [Holdouts](results/iteration3/holdout/README.md) |
| **RQ3 — Asynchronous execution** | At 1,024 commands/block, verified p95 latency improved by 2.29–2.78× and verified throughput by 21–25%; both modes accumulated backlog. | [Pipeline](results/iteration2/pipeline/README.md) · [Heavier workloads](results/iteration3/heavy/README.md) |
| **RQ4 — Consensus timing** | At 4.92 offered blocks/s, the tested MonadBFT configuration's p95 fell from about 7.37 s to 0.84 s after shortening its vote pace while retaining the 500 ms base timeout. | [Comparison](results/iteration3/comparison/README.md) · [Timing controls](results/iteration4/attribution/README.md) · [Evidence replay](experiments/iteration4/attribution/evidence.md) |

These results are measurements of specific implementations and workloads, not claims about production blockchain capacity or universal protocol superiority. The original host had four CPU equivalents and 16 GiB of memory. The [findings index](docs/experiment-index.md), [experimental protocol](docs/experimental-protocol.md) and [independent reproduction guide](results/reproduction/README.md) provide the detailed methodology and evidence. Historical RQ3A/RQ3B labels correspond to RQ3/RQ4 in the paper.

The `main` branch is the canonical development branch and includes all integrated experiments. The fixed research artifact snapshot is [`8af4e4d`](https://github.com/sabunjpeg/clob-rs/tree/8af4e4d). Use each experiment's measured commit, configuration and dependency versions for timing reproduction.

## Contributing

Contributions to the protocol, native execution, validator integration, testing and reproducibility are welcome. Open an [issue](https://github.com/sabunjpeg/clob-rs/issues) to discuss architectural changes or report a reproducible problem.

Before submitting changes, run the relevant tests and preserve deterministic matching and settlement semantics. Follow the [repository development guidelines](AGENTS.md). Performance changes should include paired measurements, correctness checks and clearly stated measurement boundaries.
