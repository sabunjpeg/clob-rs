# Locally scheduled batch arrivals

This RQ1 development panel submits the same canonical v1 traces to the native engine and to the Solar/REVM exchange. A fixed seed generates 131,072 commands, 64 per batch, with 4,096 initial resting orders. The synthetic mix is 48% passive, 44% cancellations and 8% marketable. The release binary uses the existing v1 generator and retains its admission checks. The panel has one producer and one execution worker. The Linux affinity mask and cgroup quota are recorded with each run.

For a requested rate of (r) commands per second, the producer schedules a batch (k) nanoseconds after the common start time, where (k) is the floor of (10^9) times the number of preceding commands divided by (r). It submits the batch index to an unbounded FIFO channel at that deadline. It sleeps then spins near the deadline and records the actual timestamp immediately before sending. It never waits for a receipt. The worker receives the batch, applies the actual state transition for every command and collects ordered receipts. The EVM worker encodes transactions, commits each in-memory REVM result and decodes fills and reverts. Completion is timestamped after the last receipt in a batch. The producer, queue and worker are in one process and share a monotonic clock. There is no network hop.

Each raw row records batch command count and scheduled, submitted, service-start and completion timestamps. The three actual waiting depths count submitted commands whose batch has not started at each observation time. Ties include all events at the same timestamp. Scheduled-but-unfinished commands also include producer lateness, waiting and in-service work. The arrival horizon is total commands divided by the offered rate. Every admitted batch drains; the report distinguishes work that finishes by the horizon from work that completes later. Every invocation verifies all ordered receipts and the final semantic snapshot against native replay after drain.

## Reproduction

Run from the root of a clean checkout on Linux. Use the same two allowed logical CPUs across methods, with no other active builds or benchmarks. Substitute an available pair if CPUs 0 and 1 are outside the eligible mask and record the difference.

```bash
experiments/evm/build.sh
taskset -c 0,1 python3 experiments/evm/open_loop.py calibrate target/load-calibration
python3 experiments/evm/open_loop.py freeze target/load-calibration target/load-matrix.json
taskset -c 0,1 python3 experiments/evm/open_loop.py collect target/load-matrix.json target/load-sweep
python3 experiments/evm/analyze_load.py target/load-sweep target/load-analysis
```

A practical rerun can instead supply the archived matrix to `collect` to reproduce the exact offered rates. Each cell uses a fresh process and a newly initialized engine. The producer starts after genesis has been verified; the retained native genesis in the EVM process and getter checks have the same boundary as the bounded replay. Setup and the final full native replay lie outside the arrival window. The driver hashes the exact canonical input and both binaries/artifacts; plain inputs remain in `target/evm-load-inputs` for inspection. Regenerate the precise bytes with `clob-evm load-trace 131072 SEED`.

The calibration submits above both runtimes' service capacity and estimates saturated service rate between the first actual start and last completion. The frozen sweep uses 0.50, 0.85 and 1.25 times each estimate, rounded to 100 EVM or 1,000 native commands/s. The EVM 0.85 rate is also submitted to native as a shared absolute anchor. Three input seeds, 7, 41 and 109, run in a fixed randomized order. Each rate/seed/method combination has one run. The executable calibration and selection rules preserve all cells.

A finite run meets the declared operating criteria when at least 99% of commands have been submitted and 99% have completed by the arrival horizon, batch scheduled-to-completion p95 is at most 20 ms, and mean scheduled unfinished work at ideal arrivals in the last quarter exceeds the first-quarter mean by at most one 64-command batch. Percentiles are nearest-rank across batches. Each batch in these traces has 64 commands, so their weights are equal. The stimulus is finite and bursty at batch granularity. The native windows near saturation can be brief and sensitive to OS scheduling. A passing sweep cell supports a finding about this input, arrival pattern and host. Establishing long-horizon sustainable throughput requires prolonged offers and further repetitions.

## Cloud findings

The frozen cloud sweep ran at source `52b6d81f65ce29fc65cc35a9f4aeb664f893f6ab`. All 21 cells drained 131,072 commands, matched every native oracle receipt and reached the same per-seed final snapshot. The table reports medians of the three seed-level observations. The last column counts seeds that passed all four frozen criteria. [Matrix](../experiments/evm/load-matrix.json) · [Raw sweep](../results/evm/load/sweep/manifest.json) · [Per-run metrics](../results/evm/load/per-run.csv)

| Method | Offered commands/s | Batch p95 (ms) | Completed by horizon | Seeds passing |
|---|---:|---:|---:|---:|
| Native | 38,800 | 0.196 | 100.00% | 3/3 |
| Native | 1,455,000 | 0.047 | 100.00% | 3/3 |
| Native | 2,473,000 | 0.091 | 99.95% | 3/3 |
| Native | 3,637,000 | 6.592 | 84.08% | 0/3 |
| Solidity/REVM | 22,800 | 2.850 | 100.00% | 2/3 |
| Solidity/REVM | 38,800 | 51.573 | 99.85% | 1/3 |
| Solidity/REVM | 57,000 | 454.678 | 82.18% | 0/3 |

At 38,800 commands/s, native met the criteria on each seed. The EVM met them on seed 109, with p95 of 18.5 ms; seeds 41 and 7 reached 51.6 and 131.3 ms. At 22,800, all three EVM runs finished by their horizon. Seed 7's mean backlog grew by 86.25 commands between the first and last quarters, exceeding the predeclared tolerance of 64 commands. At 57,000, every EVM run accumulated a queue and required additional drain time, with a median drain of 470 ms. With native execution at 3,637,000, all three runs also missed the completion gate. These short, single-host traces establish finite-load behavior at the tested operating points. There are three seed-level observations at each point; high-rate native horizons lasted only 36–90 ms.

![Scheduled-to-completion batch latency for native and EVM replay](../results/evm/load/batch-latency.png)

Both axes are logarithmic. The horizontal axis covers the range tested for each method. The colored lines connect medians across seeds, with individual seed outcomes and their full range plotted at each rate. The dashed line marks the 20 ms p95 gate. Other acceptance criteria concern completion and backlog.

An independent rerun repeated all 21 cells and reconstructed queue and latency statistics from both sets of raw timestamps. At the shared 38,800 rate, the repeated native median p95 was 0.150 ms (3/3 seeds passed), and the EVM median was 40.934 ms (0/3 passed). At 22,800, one EVM seed passed in the repetition. Both methods again missed the criteria on every seed at their highest offered rate. At the intermediate native rates of 1,455,000 and 2,473,000, two of three seeds passed on repetition. These variations limit threshold estimates on the shared host. [Independent comparison and raw observations](../results/evm/load/reproduction/README.md)

A separately frozen follow-up tested one lower EVM bracket at 11,400 commands/s after the original lowest rate produced mixed eligibility. All three seeds met the original four criteria. Their batch p95 values were 2.40–3.41 ms. The original matrix, cutoffs and observations are preserved. [Follow-up plan](../experiments/evm/load-lower-bracket.json) · [Raw data and per-run metrics](../results/evm/load/lower-bracket/per-run.csv)

The independent lower-rate repeat also passed on all three seeds. All six observations finished every submitted command by the arrival horizon. Median scheduled batch p95 was 2.797 ms in the original supplement and 3.052 ms in the repeat. [Independent observations](../results/evm/load/reproduction/README.md)
