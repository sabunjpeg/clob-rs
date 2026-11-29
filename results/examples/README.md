# Milestone 001 cloud observations

Measured from a clean, detached worktree of `57ee178f70fbb6ec476c814d565b563d25f6c276`, starting with an empty target directory. The measured Rust sources and lockfile are identified by both Git revision and source SHA-256 in each report. The host ran Debian 13 on x86-64 AMD EPYC 9V74, with a four-CPU cgroup quota, 16 GiB memory limit and Rust/Cargo 1.100.1. The engine uses one thread.

Seed 41, 10,000 commands per repetition, one untimed warm-up, three measured repetitions. Operation counts below are per repetition. Pooled rate divides the 30,000 attempted commands by the sum of their three elapsed times. All commands in these two synthetic profiles succeeded, so their attempted and accepted rates coincide.

| Profile | Accepted placements | Successful cancels | Trades / lots | Open at start → end | Raw elapsed (ms) | Pooled commands/s |
| --- | ---: | ---: | ---: | ---: | --- | ---: |
| Balanced | 7,000 | 3,000 | 2,000 / 2,000 | 256 → 1,460 | 2.824303, 2.921840, 3.068480 | 3,403,435 |
| Cancellation-heavy | 4,000 | 6,000 | 500 / 500 | 4,096 → 1,395 | 2.847748, 3.024794, 2.917303 | 3,413,029 |

The timed boundary covers local in-memory replay and creation of ordered receipts. It excludes initialization, verification, hashing, persistence and networking. The profiles differ in initial depth and operation mix. These millisecond-scale shared-host observations cannot establish a performance difference between the profiles or capacity for a deployed exchange. There are zero per-operation latency samples.

Each profile directory contains the raw per-repetition JSON and the exact input file compressed with gzip. The stored trace hash is over the decompressed bytes. Every measured repetition matched its warm-up's state and receipt digests and passed untimed invariants. The verifier decompresses and independently hashes the archived input, executes it again through the replay CLI, and recomputes the reported rates.

```bash
cargo run --release --locked -p clob-rs-bench -- --config experiments/native-smoke.json
cargo run --release --locked -p clob-rs-bench -- --config experiments/cancel-heavy.json
python3 experiments/verify_examples.py
```

## Inventory and batch experiment

Across four seeds (7, 41, 109, 457) and batch sizes 1, 64 and 256, all 24 profile/seed/batch combinations completed their requested 10,000 operations and passed their invariant and warm-up digest checks. The balanced runs ended with 1,444–1,482 open orders. The cancellation-heavy runs ended with 1,388–1,414. The per-trace fingerprints and counts are in [profile-probes.csv](profile-probes.csv).

Reducing the cancellation-heavy initial book from 4,096 to 256 at seed 41 and batch size 64 failed during generation at the batch starting at position 768. This explains the larger initial inventory. The harness exited before timing and recorded a failed status. No missing-order cancellation was counted as successful.

Reproduce these probes with Cargo and jq from the repository root. Each run prints the path to its raw report. The last invocation is the deliberate inventory failure and should exit nonzero.

```bash
probe_dir=$(mktemp -d)
for profile in native-smoke cancel-heavy; do
  for batch in 1 64 256; do
    jq --argjson batch "$batch" \
      '.seeds=[7,41,109,457] | .repetitions=1 | .profile.batch_size=$batch' \
      "experiments/$profile.json" > "$probe_dir/$profile-$batch.json"
    cargo run --release --locked -p clob-rs-bench -- --config "$probe_dir/$profile-$batch.json"
  done
done
jq '.profile.initial_book_size=256' experiments/cancel-heavy.json > "$probe_dir/understocked.json"
cargo run --release --locked -p clob-rs-bench -- --config "$probe_dir/understocked.json"
```

## Correctness checks on the measured revision

Formatting, Clippy with warnings denied and all 16 workspace tests passed in the clean worktree. The extended property run passed 4,096 bounded sequences at seed 41001. The six-command edge fixture produced one accepted placement, one successful cancel, four business rejections and one two-lot trade. The fixed hashes agree with the hand-calculated settlement. The command lines and measurement method are in the [reproduction guide](../../docs/reproduction.md).
