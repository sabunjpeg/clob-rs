# Development pilot analysis

These rules apply to bounded cloud experiments. They are frozen before collecting comparative measurements. Each panel must also record its executable matrix and implementation revision before timing.

## Pairing and endpoints

A pairing unit has an identical genesis, ordered trace, worker budget and reset policy across the methods compared. Keep the warm-up separate. Record the method order and randomization seed. Reproduction uses a fresh checkout, a new run ID, and the same inputs. Report it separately from the original sample.

For each pair compute elapsed time of the declared reference divided by elapsed time of the comparison method. Ratios above one mean the comparison method completed the same work sooner. The primary component endpoint is whole-trace elapsed wall time including scheduling, execution and receipt construction. Retain all individual observations and report the median paired ratio per configuration. If a seed has multiple repeats, first take its median paired ratio. Give the range and the number of independent seeds. With six or more independent seeds, also report a percentile 95% interval for the median using 10,000 paired seed resamples with replacement (PRNG seed 41001). With fewer seeds, show individual points or ranges. Repeated execution on the same archived trace describes run-to-run variation conditional on that trace.

Report completed and accepted command rates, actual fills, rejects, and where available CPU, memory, block latency and instrumented scheduling costs. For paired runtime comparisons record gas separately. Time spent parsing, resetting state and hashing must be identified. Block latency requires elapsed samples for individual blocks. Stream latency requires scheduled arrival and completion timestamps.

## Validity and failed runs

A mismatch in canonical inputs, state, ordered receipts or required counters invalidates a timing pair. Preserve the raw observations, the reason and the attempted configuration. An interrupted run carries an incomplete status. Retain slow valid observations. Show skipped configurations and missing baselines explicitly. A consensus panel must have demonstrated replica agreement, recovery and an equivalent execution-finality boundary before it can produce a finalized-fill figure.

This host provides four CPU equivalents and 16 GiB. These are shared-host pilots. A separate open-loop experiment is needed to estimate sustainable load. Before any final open-loop collection, record its offered-rate sweep, arrival and drain windows, latency target, required completion fraction and backlog-growth test. No finality or sustained-capacity estimate can be derived from a bounded replay.
