# Four-book optimized runtime comparison

The four markets trade the same base and quote assets and share balances and accepted order IDs. Each book has its own resting priority. A block executes cancellations first, preserving submission order within each class. All methods consume the exact v2 funding, initial resting orders and original submission batches from the native scheduling generator. The EVM contract uses the admitted owner argument. Each measured order owner maps to its own prevalidated Ethereum sender (`0x42` repeated 12 times followed by the big-endian `uint64` owner) with an independent nonce sequence. Genesis funding uses the setup actor. Gas and base fee prices are zero. These equal EVM envelopes across serial and parallel replay allow independent owners to execute concurrently. Their sender topology differs from the single-sender [one-book pilot](parallel-evm-pilot.md), so the two panels cannot identify a market-count effect in isolation.

Before collecting times, compare the native oracle with the same Cancun contract on PEVM's serial REVM 38 path and PEVM's four-worker executor. Check all five generator profiles with all six seeds, including the small- and large-batch profiles. Add the directed two-book shared-collateral fixture to check wrong-market cancellations, duplicate IDs across books and dynamic counterparties. Every EVM transaction must agree on storage/account updates, gas, logs and return/revert bytes. A diagnostic indicating internal fallback fails the gate. Check full canonical genesis and final state, ordered canonical market receipts and every business rejection against the native oracle. The correctness probe queries every referenced order ID and funded owner. Ethereum getter calls are outside all timings.

## Frozen primary design

Use the uniform, hot-market and shared-owner profiles from the native scheduling experiment. Each contains 1,536 admitted commands in 24 batches of 64 over four books. Seeds are 41, 43, 47, 53, 59 and 61. For each seed and profile, run native sequential, static partitioning with two and four workers, conflict-specification DAG with four workers, and PEVM sequential, two-worker parallel and four-worker parallel execution. Static is the common native partitioning baseline. The DAG provides a separate sensitivity result. A pseudorandom permutation seeded with 366142 determines seed/profile order and then method order. The independent run uses seed 366143 for its schedule. Each invocation performs one excluded warm-up and one measured replay from a fresh initialized state. Timers include full Rust market receipts and state updates. CPU time and maximum RSS are process-level measurements that include setup, warm-up and verification. The replay timer, thread budgeting, cleanup behavior and gas-envelope boundary follow the one-book protocol. Data describe in-memory component replay on this cloud host.

Record all 126 measurements from each run, including negative effects, real business rejections and per-batch observations. Report the median across six separately generated traces per condition. Use paired native/PEVM throughput ratios for matched worker counts. For uncertainty, resample the six whole paired seed units 10,000 times with replacement (fixed seed 93317) and report the 2.5th and 97.5th percentile median ratio. Individual commands or batches are not independent replicates of a whole-trace speedup. An independent reproduction supplies a separate 126-row matrix with the same trace, state and receipt digests. Primary and reproduction remain distinct.

Build the versioned Solidity artifact using `experiments/evm/markets/build.sh`. Build the PEVM executables with the pinned lockfile and `experiments/parallel-evm/build.sh`. Build `clob-schedule` in release mode using its own lockfile. Run from the repository root with a fresh directory for each command.

```bash
python3 experiments/parallel-evm/four_books.py check "$run_dir/v2-check" "$compiled_v2" \
  "$pevm_bin_dir/clob_probe" "$pevm_bin_dir/pevm_measure" "$schedule_bin" \
  --check-fixture experiments/evm/markets/shared-collateral.json
taskset -c 0-3 python3 experiments/parallel-evm/four_books.py primary "$run_dir/v2-primary" "$compiled_v2" \
  "$pevm_bin_dir/clob_probe" "$pevm_bin_dir/pevm_measure" "$schedule_bin"
taskset -c 0-3 python3 experiments/parallel-evm/four_books.py reproduce "$run_dir/v2-independent" "$compiled_v2" \
  "$pevm_bin_dir/clob_probe" "$pevm_bin_dir/pevm_measure" "$schedule_bin"
```
