# Reproducing milestone 001

From the repository root on a host with Git and rustup, activate Cargo on PATH (on this Debian cloud host, `source ~/.cargo/env`). The toolchain file selects Rust 1.100.1 with Clippy and rustfmt. Cargo fetches the versions in the committed lockfile. Python 3 is needed only for the archived-evidence check. Run the following commands in order.

```bash
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo run --release --locked -p clob-rs-bench -- --config experiments/native-smoke.json
cargo run --release --locked -p clob-rs-bench -- --config experiments/cancel-heavy.json
python3 experiments/verify_examples.py
```

For a longer differential check, run the command below. Each generated sequence has 1–95 commands. An independent model starts at genesis, scans and sorts its own orders, and applies its predicted fills. After each command the test checks the receipt's ID, position and outcome. It compares the entire canonical snapshot with the model, including live order quantities, ownership, priorities, consumed IDs, next sequence and collateral. It replays each sequence from fresh genesis. Proptest shrinks failures and reports a regression seed for replay.

```bash
PROPTEST_CASES=4096 PROPTEST_RNG_SEED=41001 cargo test --locked -p clob-rs-core --test properties
```

The six-command interchange fixture provides a small cross-runtime target. A cancel misses a later placement, the placement encounters its owner's ask after a possible fill, and a retry after cancellation fills two lots at seven quote each. The buyer ends with four base units and 36 quote units. The fixed digest test checks the independently calculated final snapshot and ordered receipts.

```bash
cargo run --release --locked -p clob-rs-bench -- --replay crates/clob-rs-workload/tests/fixtures/edge-v1.json
```

## Workload construction

The config selects operations, batch size, initial book size, passive/cancel/aggressive percentages, seeds, warm-ups and repetitions. Ratios are synthetic. The generator apportions exact integer counts by largest remainder, breaking ties in passive, cancel, aggressive order. It shuffles the schedule with Fisher–Yates using SplitMix64 and rejection sampling for bounded draws. Seeds reproduce the same commands for a given version and configuration. The canonical trace is the portable input for paired measurements.

Initial orders alternate sides. Passive GTCs buy at 90–99 or sell at 101–110 for one to four lots. Aggressive IOCs take one lot at a crossing limit. Each side uses 16 separate prefunded owners. At each batch start the generator selects live cancel targets uniformly without replacement, applies fixed cancellation priority, then executes that batch before sampling the next one. If liquidity cannot support a requested cancel or aggressive fill, generation fails with the command or batch position. Changing the initial inventory or batch size produces a different trace. The normal profiles exercise successful paths. Rejection coverage comes from the edge fixture and correctness suite.

## Measurement and output

Each invocation writes `trace-<seed>.json`, `status.json` and, on completion, `run.json` under a fresh `results/runs/` directory. A failure records its error and seed, and an interrupted run retains an incomplete status. Large raw directories are ignored by Git. The report contains the exact config and command, machine limits, Git revision and dirty flag, and a SHA-256 over sorted path/content-hash pairs for the Cargo inputs, toolchain and crate files. Unavailable metadata is JSON null. Use the documented Cargo entry point from the checkout being measured.

Each warm-up and repetition clones the same initialized engine. The monotonic interval starts after setup and outer receipt-vector preallocation. It covers command dispatch in canonical order, reservations, matching, settlement, updates, and receipt construction including internal allocations. It ends before summary counting, serialization, SHA-256 and full-state verification. Warm-up results serve as the digest reference. Generation, initialization, reset, formatting and filesystem I/O are outside the interval. Per-command latency sampling is disabled.

Attempted rate is submitted commands divided by elapsed seconds. Accepted rate uses accepted placements plus successful cancels over the same interval. Completed includes business rejections. Fills and lots are separate trade-event measures. The summary pools counts and elapsed times over the measured repetitions for each seed. These short, closed-loop component runs support harness development. Production order flow, durability, authentication, scheduling, VM costs and consensus latency require separate experiments.

CI runs formatting, linting, tests and the archived-evidence verifier with the pinned toolchain and lockfile. The verifier replays both saved traces, checks their input, initial-state, final-state and receipt hashes, and recomputes the arithmetic in the historical reports. CI applies no throughput threshold. The next milestone replays these traces and compares canonical outcomes with an equivalent Solidity contract compiled with Solar on a pinned EVM.
