# Paired sequential replay

Use this matrix with the checked-in pilot analysis rules. Each profile has six independently generated seeds, 10,000 commands, one excluded warm-up and one measured run per method and seed. The balanced and cancellation-heavy seed-41 bytes must match the archives. The cancellation-surge profile starts with 10,000 orders to supply its cancellations. Depth and mix vary together across profiles. Estimate the native advantage within each profile as EVM elapsed time divided by native elapsed time. Resample seeds within profile.

Build both release executables in a clean checkout. The commands below use the first CPU in the current affinity mask for both methods. Keep the host quiescent during measurement. Generate separate output directories for independent reproductions.

```bash
cargo build --release --locked -p clob-rs-bench
experiments/evm/build.sh
python3 experiments/paired/rq1.py prepare . target/paired-inputs
cpu=$(python3 -c 'import os; print(min(os.sched_getaffinity(0)))')
taskset -c "$cpu" python3 experiments/paired/rq1.py measure . target/paired-inputs target/paired-results
```

The manifest identifies the binaries, compiled contract, matrix, source revision and resources. Each JSONL row contains the invocation, verification, warm-up or measured result and any diagnostics. Each method starts in a fresh process. The warm-up primes host code and file caches. Release timing starts within the process after genesis and excludes verification. Keep incomplete and failed directories when rerunning.
