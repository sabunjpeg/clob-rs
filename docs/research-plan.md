# clob-rs research plan

## Objective

Produce an executable artifact and independently reproducible measurements for direct benchmarks and stress tests with explicit methodology and limitations.

The target architecture has consensus, native matching/accounting, and an optional EVM execution environment. Native Rust matching is intended to be embedded in every executing validator's application state machine. The initial component harness does not yet provide consensus or decentralized settlement.

## Research questions and comparisons

| Question | Controlled comparison | Stage |
| --- | --- | --- |
| RQ1: How does native order-book execution compare with EVM execution under equivalent workloads? | Same exchange semantics, initial state, traces, hardware and measurement boundaries; native and Solidity implementations | Sequential baselines first; stronger parallel EVM configurations later |
| RQ2: How do scheduling methods perform under different market/account contention? | Same native engine, changing only the scheduling method: sequential, correct market partitioning, optimistic execution, conflict-specification execution | After the sequential engine and reference tests work |
| RQ3A: What is the effect of overlapping consensus and application execution? | Same validated consensus implementation and application, changing the defined execution pipeline | Feasibility-gated distributed extension |
| RQ3B: What changes when the consensus implementation changes? | Same application and comparable guarantees; candidate HotStuff-2 and MonadBFT implementations | Separate feasibility-gated extension |

The RQ wording is a working research plan, not a completed literature or novelty finding. Implementation clients are not interchangeable configuration flags. Integration capability, licensing, protocol guarantees and version compatibility must be verified before committing to RQ3's final comparison.

## Design decisions and status

The project targets a native on-chain CLOB and uses Solar as Solidity tooling. The remaining experimental architecture and implementation details are the working research design; verify feasibility and novelty before making manuscript claims. Cancellation priority is held fixed as the selected working design, not a proof of universal fairness.

### Working design constraints

1. Use a small spot CLOB. Leverage, perpetuals, liquidations, external asset bridges and production custody are outside the first implementation.
2. Use fixed cancellation priority within a declared batch; preserve category-internal order. Price-time matching priority remains a separate rule inside each order book.
3. Use Solar for compiling the later Solidity implementation if the selected revision supports the required contracts. Do not compare compilers as a research variable.
4. Begin with an embedded EVM library for direct comparisons. Consider Reth infrastructure when it solves a demonstrated node-integration need.
5. Treat EIP-7928 as an optional modern EVM validation baseline. BAL is state access/change information, not a scheduler by itself. Compare builder and receiving-validator costs separately and account for metadata generation, transmission, and validation.
6. Keep native access-metadata protocols out of the initial scope. RQ2 can investigate local conflict specifications without adding a native BAL format.
7. Treat the scheduler as an adaptation of existing concurrency methods until a specific new contribution has been established. A speedup over a weak baseline alone does not establish novelty.

## Implementation sequence

| Milestone | Working deliverable | Completion gate |
| --- | --- | --- |
| 1 | Deterministic native CLOB, accounting, seeded traces, component benchmark | Correctness tests pass; actual reproducible sample saved |
| 2 | Equivalent Solidity CLOB, Solar build, pinned EVM adapter | Cross-runtime fills, orders, balances and rejection behavior agree |
| 3 | Scheduling comparison on the same native engine | Correctness equivalence across worker counts, seeds and contention levels |
| 4 | One consensus integration and distributed tests | Executing replicas agree on canonical state and recover under the declared fault model |
| 5 | Feasible pipeline/protocol comparisons and optional BAL EVM baseline | Explicit semantics, documented costs and comparable finality guarantees |
| 6 | Final controlled evaluation | Frozen configurations, documented hardware, raw observations, statistical uncertainty, publication figures and limitations |

The active roadmap covers all feasible milestones. The [issue index](issue-index.md) records their dependencies. The [experimental protocol](experimental-protocol.md) defines the acceptance gates.

## Measurement discipline

Component execution time, block validation time, block construction time, network commit latency and finalized-fill latency are different measurements. Name the timed boundary in every result. Record rejected operations and unsettled work. Never interpret an in-memory replay rate as sustainable blockchain throughput.

For final load testing, generate arrivals independently of completion, identify saturation, record backlog and failures, reset initial state, repeat paired seeds, and report per-run distributions. For scheduler tests, vary market concentration and account sharing independently; retain the same collateral model across methods. For consensus tests, compare final guarantees and report speculative confirmations separately.

## Target architecture

```mermaid
flowchart TD
  W[Off-chain benchmark / workload generator] --> A[Node admission and fixed semantic ordering]
  S[Solar compiler: development tooling] --> B[Solidity CLOB bytecode]
  subgraph Node[Executing validator node]
    A --> C[Consensus client: HotStuff-2 or MonadBFT]
    C --> I[Consensus-execution interface: gated or overlapping]
    I --> D[Execution scheduler]
    D --> N[Native Rust CLOB + settlement]
    D --> E[EVM runtime: comparison / composability]
    N --> K[Replicated state and commitment]
    E --> K
  end
  B --> E
  K --> M[Off-chain benchmark collector]
```

Each executing validator independently applies canonical transactions and produces consistent state. Solar runs outside the chain at build time; Reth/REVM and the native engine run inside execution. The EVM CLOB is an alternative benchmark configuration, not the final native order book. A dual runtime with composability is a longer-term design, not required for the first experiment. Reth's Ethereum-specific types and Engine API cannot be assumed to support custom BFT/transaction semantics without adaptation. Reuse only components proven compatible.

### RQ2: what changes inside the execution client

Given canonical transactions T1 Alice buys BTC ($800), T2 Bob buys ETH ($200), T3 Alice buys SOL ($700), T4 Carol buys BTC ($50), assume Alice initially has $1,000 USDC and these are independent nonmarketable limit orders except listed dependencies. T1 precedes T3 because of shared balance and T4 because of shared BTC book. T2 independent. In canonical execution T1 accepted, T3 rejected for insufficient funds, Alice retains $200 available. Other users' funds are sufficient. Parallel execution must produce the same results; don't reorder conflicting transactions to improve speed.

```mermaid
flowchart LR
  T1[1: Alice BTC] -->|shared account| T3[3: Alice SOL]
  T1 -->|same market| T4[4: Carol BTC]
  T2[2: Bob ETH]
```

| Method | Approach |
|---|---|
| Sequential | Reference, execute all canonical txs one at a time |
| Optimistic | Execute speculatively, validate read versions against prior transactions, retry conflicts (Block-STM-inspired unless actual implementation reused) |
| Static partitioning | Per-market queues with safe synchronization or fallback for shared balances; not unsafe independent execution |
| Dependency | Derive conservative resource specifications, build DAG with edges in canonical order, schedule ready transactions, commit equivalent outcomes |
| Adaptive (optional) | Choose strategy based on predicted parallelism and measured overhead; RegionFence inspiration only, not a reproduction |

Read/write conflict: `Wi ∩ (Rj ∪ Wj) != ∅` or `Ri ∩ Wj != ∅`, for i < j. Edges preserve order. Must cover account balances/reservations, order IDs, nonce/receipt effects where relevant, dynamic matched counterparties and any shared state. Unknown dependencies must serialize or fall back to validated speculation; actual accesses must be checked where using declarations. Start with conservative market-level resources or market-specific preallocated collateral; compare algorithms within the same collateral model. Add cross-market shared collateral as a separate harder workload. Canonical receipts must remain ordered independent of worker completion. For p workers, execution time is bounded below by max(total work/p, critical path work); measured speedup includes graph construction, synchronization, retries, and commitment. Do not claim new DAG scheduling or market partitioning as invented by us.

### RQ3: what changes between and across nodes

- E03: same consensus, same engine, same canonical workload; compare deliberately execution-gated progress with overlapping ordered-block execution, including bounded queues and backpressure. Consensus commit, execution completion and validated full finality are distinct. A proper distributed version requires correct delayed commitments and validation/recovery rules, not just a background thread. A simulator alone only supports simulation claims.
- E04: compare HotStuff-2 and MonadBFT using identical application state machine, pipeline mode, validator resources, workloads and equivalent security/finality definitions. Compare healthy operation and leader failures; never equate MonadBFT speculative confirmation to HotStuff-2 full finality. If implementations differ in networking/cryptography, label results implementation-level rather than pure algorithm comparisons. Avoid reinventing consensus; do feasibility tests before integration.
- Example ideal pipeline: 60 ms ordering, 40 ms execution, 1,000 commands/block: gated interval 100 ms, overlapping ideal interval 60 ms, 1.67x capacity. This is a conditional model, not measured results and not a claim of actual protocol performance. Backlog increases when ordering outruns execution.

## Detailed experimental design

| Experiment | Methods | Control / measurements |
|---|---|---|
| E01 | Native sequential vs EVM sequential; then parallel native vs parallel EVM (PEVM or suitable pinned alternative). Optional actual EIP-7928-compatible EVM configuration. | Same ordered workload and initial state, equivalent functionality and storage/validation boundaries, same CPU budget. Measure operation/block execution latency, throughput, CPU time/op, peak RSS, gas (EVM only), state and receipt equivalence. Measure builder and validator costs separately for BAL, including metadata generation, bytes and validation. |
| E02 | Sequential, optimistic, safe partitioned, conflict-specification scheduler, optional adaptive | Same native engine/collateral semantics, ordered trace, worker budget. Sweep market concentration and shared-account conflicts. Measure execution and scheduler time, speedup, efficiency, re-execution count, critical path, worker utilization, correctness. |
| E03 | Execution-gated vs asynchronous pipeline under same consensus | Same consensus, network and total resources. Measure commit/execute/finalized fill latency, sustained throughput, ordered-but-unexecuted backlog and recovery. |
| E04 | HotStuff-2 vs MonadBFT with same pipeline; optional complete 2x2 factorial comparison | Same validators, voting power, network profile, workload, engine and finality semantics. Measure full finality, provisional confirmations separately, bandwidth, recovery after leader failure and abandoned proposals. |

BAL (EIP-7928) records actual block accesses and indexed state changes; it is not itself a scheduler and not a complete per-transaction dependency graph. It is an optional **actual EVM baseline in E01**, whereas RQ2's local conflict specifications predict conservative dependencies before execution. Do not require a new native BAL protocol for MVP.

### Reproducible evaluation rules

- Distinguish microbenchmarks (component only) from node end-to-end tests. Do not compare full-node latency against isolated function latency. Measure persistence and state commitments consistently; either include equivalent work or report separately.
- Pre-generate deterministic traces with explicit seeds, initial snapshot, operation mix, book depth, market count, account contention and order arrival sequence. Ensure workloads are meaningful (not predominantly invalid cancellations/insufficient funds). Record actual mix and outcomes; optionally calibrate against permitted historical data later. No mainnet interaction needed.
- Initial candidate profiles: balanced 50/30/20; market-making 35/60/5; aggressive 30/20/50; cancellation surge 10/85/5 (% nonmarketable place/cancel/marketable commands). These are proposed synthetic proportions, not observed production data. Candidate book sizes 1k/10k/100k; markets 1/4/16/64; workers 1/2/4/8; hot market share from balanced through 100%; blocks 100/1k/10k operations. Select manageable one-variable sweeps, not full Cartesian product.
- Stress testing: open-loop increasing offered load to saturation, record queue depth, failures/timeouts, p50/p95/p99 response time. Define sustainable throughput by a frozen post-pilot latency/completion/backlog criterion. Initially 15s warmup, 60s measurement, 10 independent repetitions for selected final runs; pilot can be shorter. Randomize run order, document exact configuration, hardware/OS/CPU allocation, toolchain, Git SHA/dirty state. Report confidence intervals across independent runs; save raw data, not only figures.
- Count submitted/accepted/rejected commands, successful cancels and actual fills separately (one command can produce multiple fills). Report completed ops/s and accepted ops/s separately, and offered rate vs achieved rate. Use monotonic clock, release builds; exclude setup/warmup from timed section, report verification and serialization cost explicitly. For latency distributions specify whether rejection latency included. Use no fabricated data.
- Correctness is an acceptance gate, not a performance trade-off. Check state, canonical receipts, reservations and asset conservation against sequential replay. Quantitative expectations are directional hypotheses only: native may reduce VM overhead; concurrency may help independent workloads but lose under contention; pipeline may improve capacity but not latency; consensus effects require testing. Retain negative results.

## Technology and implementation boundaries

- Task 001: Rust, Cargo, rustfmt, Clippy, pinned dependencies, property tests and a minimal benchmark CLI. The authoritative crate names are `clob-rs-core`, `clob-rs-workload`, and `clob-rs-bench`.
- Task 002: Solar/Foundry and a pinned embedded REVM for the equivalent Solidity baseline; PEVM or another validated parallel EVM configuration later. If Solar lacks a required feature, document the blocker; do not turn compilers into a research variable.
- Task 003: simple Rust workers and dependency graph tooling as justified by the implementation. Implement safe baselines first; a Block-STM-inspired baseline is not necessarily production Block-STM.
- Tasks 004–005: candidate HotStuff-2 and MonadBFT integrations and selective Reth components only after feasibility tests; do not assume custom native state or BFT interfaces are interchangeable.
- Task 006: controlled Linux/VM infrastructure, documented CPU budgets, network emulation and statistical analysis. Use Docker, GCP and Python only when justified.

## Research and tooling references (verify before citing)

- Lissy: Experimenting with On-Chain Order Books: https://arxiv.org/abs/2101.06291 ; implementation https://github.com/MadibaGroup/2020-Orderbook . Technical benchmark inspiration; call market, not continuous CLOB.
- IEEE reference to verify: https://ieeexplore.ieee.org/document/10456889 . Document identity remains unverified. Order Book Inspired Automated Market Making, cited separately in draft: https://doi.org/10.1109/ACCESS.2024.3372402 .
- AFT 2025, Efficient Parallel Execution of Blockchain Transactions Leveraging Conflict Specifications: https://doi.org/10.4230/LIPIcs.AFT.2025.29 . Primary RQ2 inspiration; read full algorithm and artifact before reproducing.
- Block-STM: https://arxiv.org/abs/2203.06871 ; PEVM https://github.com/risechain/pevm .
- RegionFence (optional adaptive inspiration): https://arxiv.org/abs/2611.02164 ; https://github.com/ictbc-feng/RegionFence .
- EIP-7928: https://eips.ethereum.org/EIPS/eip-7928 .
- Hyperliquid docs: https://hyperliquid.gitbook.io/hyperliquid-docs . Native matching and semantic ordering reference, not proof of this artifact's performance.
- HotStuff: https://doi.org/10.1145/3293611.3331591 ; HotStuff-2 overview https://decentralizedthoughts.github.io/2023-04-01-hotstuff-2/ ; candidate code https://github.com/edgedlt/hotstuff2 and https://github.com/relab/hotstuff ; older Rust two-chain candidate https://github.com/asonnino/hotstuff .
- MonadBFT consensus and execution: https://github.com/category-labs/monad-bft ; https://github.com/category-labs/monad ; Accountable MonadBFT (distinct extension) https://doi.org/10.4230/LIPIcs.DISC.2026.47 .
- Tooling: https://github.com/paradigmxyz/solar ; https://github.com/paradigmxyz/reth ; https://github.com/bluealloy/revm ; https://getfoundry.sh/ .
