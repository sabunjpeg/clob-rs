# Open-loop scheduling component follow-up

This finite stress pilot complements fixed-input replay. The load publisher runs on its own thread and enqueues each canonical block onto a finite-workload, unbounded in-process channel at an absolute monotonic deadline. There is one execution consumer. Its persistent scheduling pool uses one worker for the sequential method and four workers for each parallel method. The generator, publisher, workers and controller share the four-CPU affinity budget. The same ordered blocks and state transition run at every load, including after the nominal horizon. No business rejection, late arrival or outstanding command is dropped.

## Freeze before testing

Use the uniform and 50%-shared-account inputs, 1,536 commands in 24 blocks of 64 for each of six seeds. Use a common offered-rate grid for each scenario. Given each method's median observed closed-loop rate across the six paired seeds in the frozen bounded pilot, include integer powers of two from floor(log2(slowest median / 2)) through ceil(log2(fastest median × 2)). This deterministic rule lets the calibration capture fast and slow methods. It may leave saturation unbracketed in a noisy finite run. Randomize the complete cell order with seed 20261130.

The offered horizon is total commands divided by requested rate. Each block is due at its first command's prefix count divided by rate. A record contains its expected arrival, actual producer send, service start and completed receipt time. All are nanoseconds relative to the scheduled origin. Summaries include actual admissions, completions and outstanding commands by horizon, full drain, schedule-to-completion p95, and maximum dispatch lateness. The backlog integral covers submitted commands waiting or in service. Verification of the full state, individual receipt identities and oracle digests occurs after drain. These components exclude public network delivery, durable consensus and external client authentication.

The predeclared finite-window criterion requires at least 99% of commands completed by the nominal horizon, p95 scheduled-to-completion block latency at most 20 ms, and average submitted-but-uncompleted commands during the final quarter no more than one block above the first-quarter average. Report pass counts across all seeds, nonmonotone cells and unbracketed limits. At 24 equal blocks, a single unfinished block exceeds the 1% allowance. A passing short window does not establish sustained service capacity. Above the producer's timing resolution, report actual dispatch lateness and admitted counts alongside offered rates.

From a clean checkout, with the primary observations file and an empty destination:

```sh
python3 experiments/scheduling/load.py /path/to/bounded/observations.jsonl /tmp/clob-rq2-load
```

The driver builds the pinned release binary, hashes the pilot calibration file and binary, regenerates inputs, excludes a full unpaced warm-up of the same method, verifies output equivalence, and saves the per-event raw observations. Independent reproductions may filter the frozen seed/scenario set using repeated `--seed` or `--scenario` options.
