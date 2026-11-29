# Milestone 1: native CLOB, correctness tests and reproducible benchmark

## Deliverable

Implement a deterministic sequential Rust spot order book, execute its tests, run a short release-mode benchmark, and save reproducible evidence. This is the executable reference for subsequent EVM and scheduler comparisons.

Use the user-selected existing `clob-rs` repository. Verify its actual remote and branch before writing. If inaccessible, report the blocker; do not create a duplicate remote repository. Work on `codex/native-baseline`. Use clear modules rather than creating placeholder consensus, scheduler, EVM, or network packages.

## Minimal structure

| Path | Responsibility |
| --- | --- |
| `crates/clob-rs-core/` | Types, matching engine, balances/reservations, batch policy, canonical export |
| `crates/clob-rs-workload/` | Seeded traces, initial states, trace serialization and replay |
| `crates/clob-rs-bench/` | CLI, configuration loading, timings and result output |
| `experiments/native-smoke.json` | Short benchmark configuration |
| `tests/` or crate-local integration tests | Behavioral and property-based correctness tests |
| `docs/specification.md` | Exact matching/accounting/ordering semantics |
| `docs/reproduction.md` | Setup, checks, benchmark commands and measurement limits |
| `docs/research-plan.md` | Current questions and next milestones |
| `.github/workflows/ci.yml` | Reproducible formatting, lint and correctness checks |
| `results/examples/` | A small genuinely measured run and its metadata |

Create only files that support working behavior. Record a tested Rust version in `rust-toolchain.toml`, and commit `Cargo.lock`. CI must use the same toolchain and lockfile.

## Semantics to specify and implement

- One spot market is sufficient for the first benchmark. Keep explicit market/base/quote identifiers so the state model can extend later.
- Use integer price ticks and quantity lots, with explicit scales. The simple initial configuration can use one base unit per lot and one quote unit per tick. Check every multiply/add/subtract that could overflow.
- Support non-marketable and marketable limit orders, GTC and IOC time-in-force, partial fills, multi-level fills, and owner-authorized cancellations.
- Match the best eligible price first, then the earliest resting order at that price. Trades execute at the resting maker's price. State exactly how priority sequence numbers are assigned.
- Prefund account balances in the fixture/initial state. Use zero fees for this milestone.
- Admit a buy only if it can reserve `limit_price * original_quantity` quote units with checked arithmetic, even if its actual fills may cost less. For each fill, charge `trade_price * fill_quantity`, release `(limit_price - trade_price) * fill_quantity`, and retain `limit_price * remaining_quantity` for a GTC remainder. Reserve the remaining base quantity for a resting sell. On cancellation or unfilled IOC expiry, release only the unused reservation. Document scales and test that surplus is not released twice.
- Define a deterministic self-trade policy. For the smallest implementation, reject the incoming order atomically if its matching path would self-trade, or use another explicit policy supported by tests. Do not silently depend on workload exclusion.
- Use a deterministic, unique order-ID policy. Define cancellation of unknown, already cancelled and fully filled orders, and attempted duplicate IDs. Rejected business operations leave all exchange state unchanged, including balances, books, reservations and internal ID/priority counters. A rejection receipt obtains its command position from the supplied canonical trace. Specify which accepted-order identifiers remain consumed after fill or cancellation.
- The execution engine accepts already ordered, prevalidated commands. Cryptographic admission and transport are later modules; do not imply signatures or a mempool were verified.
- At the batch boundary, stable cancellation priority moves cancellations ahead of placements while preserving input order within each class. A cancellation for an order created later in that batch has the documented unknown-order outcome. The sequence after this step is the reference execution order.
- Canonical snapshots and receipts must use deterministic sorting and encoding. Include market state, open orders, accounts, reservations and sequence/identifier state relevant to future execution. Use a stable digest algorithm rather than language-default hashing.

## Tests that must actually run

1. Best-price priority, FIFO within a price, maker-price execution, partial fills and multi-level matching.
2. GTC residual behavior and IOC residual release.
3. Correct remaining reservation after fills, price improvement, and cancellation.
4. Per-asset conservation: total available plus reserved balances are unchanged by trading/cancellation with zero fees and no external deposits/withdrawals.
5. No overspending or invalid available/reserved balance, including successive orders sharing one account's balance.
6. Atomic rejection of insufficient funds, zero quantity/price, checked-arithmetic overflow, duplicate IDs and unauthorized cancellation.
7. Documented self-trade and repeated/unknown cancellation behavior. For atomic self-trade rejection, test a matching path that would first fill against another account and then self-trade: the entire incoming command must roll back, including its earlier tentative fill.
8. Batch cancellation priority and category-internal stability.
9. Deterministic replay: the same initial state and canonical command trace produce identical canonical state, ordered receipts and digests in fresh engine instances.
10. Property-based tests over bounded command sequences: conservation, reservation consistency, valid book structure and deterministic replay. Preserve a useful failing seed when a test fails.

Use behaviorally meaningful fixtures and independent invariant checks. Tests should verify externally observable rules, not simply repeat the implementation's branches. Perform whole-state invariant checks outside the timed benchmark loop.

## Workload generator

Generate deterministic commands from a documented PRNG and seed. Persist the exact serialized trace and a digest so later implementations can replay the same inputs. Include an initial state digest and the batch policy/version.

Provide a small balanced profile and a cancellation-heavy profile with configurable batch size. Ratios are synthetic assumptions, not observed exchange statistics. Build each trace outside the timed replay. For a normal profile, select distinct cancellation targets resting at the start of the batch, form and canonicalize that batch, then replay it on the reference engine before generating the next batch. Preserve sufficient inventory for the intended trace length and report realized cancellation success. Cancellation-heavy profiles may deplete resting orders when successful cancellations outnumber additions; size initial inventory appropriately, or explicitly document a feasible workload mix or replenishment policy. Do not silently alter the requested workload or count fabricated cancellations. Keep same-batch placement/cancellation races in explicit edge-case fixtures instead of inadvertently dominating the normal profiles.

Initial book size and workload ratio must be configuration values. Report requested versus realized operation outcomes. Do not present a trace dominated by missing-order rejection as a high-volume cancellation success benchmark.

## Benchmark

Implement a CLI such that this command runs successfully:

```bash
cargo run --release --locked -p clob-rs-bench -- --config experiments/native-smoke.json
```

For a short initial run, use a small prefunded book, at least 10,000 attempted operations per run, and three measured repetitions after an untimed warm-up. Let the configuration control these choices. Reset to the same initial state before each repetition. Include a seed list that supports paired comparisons in later milestones.

Measure sequential component replay of an already canonicalized trace. Exclude compilation, trace generation, batch canonicalization, initial book construction, output formatting and expensive invariant scans from the timed interval. Document whether receipt construction, allocation and per-operation timing are included. If sampling operation latency, record the sampling rule and sample count; label sparse tail estimates. Future scheduler experiments must include dependency construction and scheduling costs in their reported execution time.

Record at least:

- Exact experiment configuration, seed, trace digest and initial-state digest.
- Git revision and dirty status; hash of the source snapshot or a commit that identifies the measured code.
- Rust/Cargo versions, build profile, OS, CPU architecture, available CPU count and memory information where accessible. Mark missing details as unavailable.
- Attempted and completed command counts, accepted placements, rejections by reason, successful/failed cancellations, fills, filled quantity and resting-order counts.
- Elapsed execution time, attempted command replay rate and accepted-operation rate with unambiguous denominators.
- Per-operation processing latency summaries when measured, including the sample count.
- Final canonical state/receipt digests and the result of untimed post-run invariant checks.
- Raw per-run observations and a summary generated from those observations; distinguish warm-up from measured runs.

Enforce a non-overlapping command-count identity:

```text
successful_commands = accepted_placements + successful_cancellations
rejected_commands = rejected_placements + failed_cancellations
attempted_commands = successful_commands + rejected_commands
```

A fully filled incoming order is one accepted placement. Count each fill once as a separate trade event; never add fills to command throughput. When every attempted command returns a receipt, completed commands equal attempted commands, including business rejections. Report harness crashes or incomplete processing separately.

Save CSV or JSON results, the exact command and a short limitations note under `results/examples/`. These are development measurements in the observed cloud environment. Do not claim blockchain finality, multi-node capacity, sustainable open-loop throughput, or performance gains over unimplemented baselines.

## Required execution and finish conditions

Run and report:

```bash
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo run --release --locked -p clob-rs-bench -- --config experiments/native-smoke.json
```

Fix relevant failures, then verify that the documented setup and commands work from a fresh checkout/worktree or equivalent clean build context. Distinguish a successful local run from a remotely executed GitHub Actions run. Add CI configuration without claiming its remote status unless observed.

In the final report, include repository/branch location, actual changed modules, exact test outcomes, measured result paths, environment details, limitations and the next task: equivalent Solidity execution and differential tests.

## Later milestones

Do not make this milestone depend on Solar, Foundry, REVM, PEVM, Reth, RocksDB, a parallel scheduler, BAL, HotStuff-2, MonadBFT, Docker networking or cloud VM provisioning. They remain staged research work. Do not create dummy implementations or simulated finality numbers in their place.
