# RQ2 component pilot

Build with the repository toolchain, then run the commands below from the repository root. Python uses its standard library. Supply fresh result directories. The evidence manifest records the exact Python version for deterministic regeneration.

```sh
cargo fmt --manifest-path experiments/scheduling/Cargo.toml -- --check
cargo clippy --locked --all-targets --manifest-path experiments/scheduling/Cargo.toml -- -D warnings
cargo test --locked --manifest-path experiments/scheduling/Cargo.toml
cargo build --release --locked --manifest-path experiments/scheduling/Cargo.toml
python3 experiments/scheduling/pilot.py check /tmp/clob-rq2-check
python3 experiments/scheduling/pilot.py measure /tmp/clob-rq2-pilot
```

`generate.py uniform 41 /tmp/trace.json` regenerates one input. The release binary accepts `replay TRACE METHOD WORKERS` and prints the complete canonical state and ordered receipts. The check runner compares both full structures on every method against sequential execution and checks balances, reservations, priority and global IDs.

## Frozen matrix

The development run pairs seeds 41, 43, 47, 53, 59 and 61 across ten method/worker combinations. The sequential executor uses one worker. Static, optimistic and dependency schedulers use one, two and four workers. A single binary operates with four logical CPUs in its affinity mask on the four-CPU cloud quota. Rayon pools persist across a full trace. CPUs may be shared with other cloud tenants.

Each trace has four books, 36 fixed accounts, 96 initial orders and 1,536 measured commands. The anchor has blocks of 64, uniform market choice and eight distinct trading accounts per market. Four one-axis changes concentrate 90% of submissions on book zero, select from four common accounts for 50% of newly generated submission-owner choices, or set block size to 16 or 256. A cancellation uses the owner of its original order, so the realized shared-owner rate varies. The generator draws deep bids for future cancellation, resting offers and marketable IOC bids. Fixed finite funds yield both business rejections and fills. Regeneration is sensitive to Python version. Every input is checked against its recorded byte hash.

The runner randomizes seed/scenario order and the method order within each pair with seed 20261129. It precomputes one sequential reference per input. Each fresh process builds genesis, runs an excluded whole-trace warm-up and times one full replay on fresh state. The aggregate timer includes output receipt assembly and block timing instrumentation. Each block sample includes scheduler planning, queue creation, worker dispatch, copying, version validation, retries and receipt assembly. File reads, canonicalization, hashing, snapshots, invariant checks, process and pool startup are outside measurement. Per-block nanoseconds support block-time quantiles only. No network, disk durability, client arrivals or saturation measurements enter this panel.

The optimistic implementation copies working-set accounts, cloned book state and the relevant ID history into private projections, validates recorded reads against committed versions, and retries stale projections. Static uses the same projection primitive on per-market queues, serializing an entire overlapping batch. Conflict specifications conservatively include crossing prior GTC placements and live orders. The dependency scheduler orders potentially overlapping commands by their resources and executes ready levels; its critical path counts unit-cost nodes. Recorder overhead, copying and deterministic merging are part of these specific implementations. These are whole-system scheduler comparisons. The project attributes no measured difference solely to theoretical parallelism.

The comparison uses all six seed-level paired sequential/method time ratios. Report medians and seed-level bootstrap intervals; command-level or block-level samples cannot serve as independent throughput replications. Retain rejected inputs and slower methods. There are 300 planned measured rows. Each row includes state, receipt and exact regenerated trace hashes, source revision, method, realized counts, aggregate time, individual block times and planning/retry/fallback counters. The manifest records binary hash, run status, times, toolchain, CPU budget and exact invocation.

The per-worker busy-time counter covers private projection construction and execution using elapsed wall time. It excludes main-thread serial fallback, validation, retries and graph planning. It does not measure OS CPU utilization.
