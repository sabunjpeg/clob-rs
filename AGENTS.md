# clob-rs repository instructions

## Purpose

Build a reproducible research artifact for a decentralized limit order book. The intended native CLOB is part of the blockchain's replicated state transition: executing validators apply matching and accounting rules themselves. The first milestone tests that component independently. It must not be represented as a completed blockchain, a decentralized deployment, or a measurement of network finality.

Read `docs/research-plan.md`, `docs/experimental-protocol.md`, and the assigned issue in `docs/issue-index.md`. The v1 specification and baseline fixtures remain the reference for single-market execution. The research roadmap covers each feasible panel.

Use isolated task branches. Review each change independently and run the stated gates before integrating into `research/integration`. The owner decides on merges to `main`, changes to settlement or finality, and paid infrastructure. Serialize performance runs on shared compute and record the exact source and inputs. Keep blocked comparisons open with the evidence needed to resume.

## Working style

- Use small, cohesive Rust modules. Introduce an abstraction only when the implementation needs it. Use `experiments`, not `lab`, in project naming.
- Preserve existing user changes and instructions. Work on a task branch.
- Implement, execute, inspect evidence, and fix relevant failures. A directory scaffold or an unexecuted test suite is not a completed implementation task.
- Pin the tested Rust toolchain and dependencies. Commit the workspace `Cargo.lock`.
- Document material semantic decisions before implementing them. Do not change settlement, collateral, or ordering semantics to make a benchmark faster.
- State real blockers explicitly. Never describe an unexecuted command as passing.

## Research decisions

- RQ1 compares semantically equivalent native and EVM CLOB implementations.
- RQ2 studies native execution scheduling. Its methods must match a sequential reference's canonical state and ordered receipts.
- RQ3 concerns consensus/execution integration and, subject to feasibility, protocol comparisons. It follows the core execution experiments.
- Cancellation priority is a fixed batch-ordering policy, not a standalone research variable. Execution scheduling preserves that policy's outcomes.
- Solar is the chosen compiler for the Solidity milestone. Do not introduce a compiler-comparison experiment. Verify compatibility at that milestone; report a blocker rather than silently claiming unsupported tooling works.
- Reth components are candidates for later integration, not a mandatory dependency of the native component benchmark.
- Actual EIP-7928 support may provide a later EVM validation baseline. A native BAL redesign is not required.
- The proposed clob-rs scheduler is a research artifact, not an established named algorithm. Adapt the cited methods and establish the precise difference before claiming algorithmic novelty.

## Correctness

- Represent prices, quantities, and balances with integer ticks/lots and checked arithmetic. Do not use floating point in consensus-visible state transitions.
- Test matching priority, partial fills, reservations, per-asset conservation, authorization, rejection atomicity, and deterministic replay.
- Canonical state and receipts must not depend on map iteration order, thread timing, host clocks, or storage layout.
- Distinguish prevalidated commands from cryptographically authenticated external transactions. The first milestone may use the former and must state that boundary.

## Evaluation

- Save raw measurements with seeds, configuration, initial-state and trace digests, Git revision/dirty status, tool versions, machine information, and measurement boundaries.
- Report accepted, rejected, cancelled, and filled outcomes separately. A rejected operation is not a successfully accepted order or an executed trade.
- Keep workload generation and expensive invariant checking outside execution timing unless their cost is the explicit subject of the experiment.
- Label cloud measurements as development results. The previous chat's numerical illustrations are not observations and must never appear as measured results.
- Keep small reproducible fixtures and samples in Git. Keep build products and large raw datasets out of ordinary source commits.

## Validation commands

Milestone 1 must make these commands work and document the actual results:

```bash
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo run --release --locked -p clob-rs-bench -- --config experiments/native-smoke.json
```

Provide a repeatable CI workflow for formatting, linting, and correctness tests. Do not enforce absolute performance thresholds on shared CI runners.

## Open-source hygiene

Keep the public repository limited to technical project material. Do not commit private conversation transcripts, personal information, credentials, or unpublished reviewer feedback. Preserve the existing repository license and README; if no license is present, flag it for the owner to decide. Never assume an existing remote has been renamed or authorized for a push.
