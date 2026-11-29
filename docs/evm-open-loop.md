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
