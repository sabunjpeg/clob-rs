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

## Results and figures

Run the following command from the integrated checkout. The two CSVs contain the unrounded estimates and resource or scheduler diagnostics plotted from the original observations. The independent replication in `results/reproduction` retains its own run records and variance analysis.

```bash
python3 experiments/paired/figures.py results/paired/rq1 results/scheduling/primary results/paired
```

In the sequential figure, each small point is a distinct seed. Diamonds are median within-seed EVM/native time ratios. In the scheduler figure, points are median sequential/scheduler time ratios. The dashed line marks equal elapsed time. Whiskers in both plots are 95% percentile intervals from 10,000 paired seed-level bootstrap samples. There are six independent seeds per condition. The bootstrap describes this small synthetic sample. Cloud-host timing variance is visible in the separate reproduction.
