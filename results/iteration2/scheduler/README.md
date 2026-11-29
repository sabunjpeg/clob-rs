# Second scheduler iteration

Sparse state updates reduced four-worker replay time relative to both original speculative schedulers on each of the five workloads. Eliminating singleton dispatches reduced hot-book DAG time by another factor of 8.44 in the primary run and 7.16 in the independent run. Direct sequential execution remains the strongest general baseline in this experiment. The adaptive method approached its speed when it chose the direct path and lost over half its throughput when it partitioned the six 256-command blocks. [Original iteration](../../scheduling/README.md) · [Design, profiling decision and commands](../../../docs/iteration2/scheduler.md)

## Paired four-worker results

Each entry gives the median of six paired seed-level elapsed-time ratios, followed by a 95% percentile-bootstrap interval. Each seed used the median of two repetitions. A ratio above one favors the method in the second column. All five workloads contain 1,536 commands across four books. Uniform, hot and shared-account traces have 64-command blocks. All ten methods appear in the primary and independent datasets. Every contrast at one, two and four workers, including comparisons with direct sequential execution, is available in the table. [225 paired comparisons](analysis/effects.csv)

| Workload | Reference divided by candidate | Primary | Independent |
| --- | --- | ---: | ---: |
| Uniform | Original optimistic / sparse optimistic | 2.47 [1.86, 2.86] | 2.52 [1.96, 2.87] |
| Uniform | Original DAG / sparse DAG | 1.96 [1.69, 2.46] | 2.01 [1.63, 2.75] |
| Uniform | Coarse partition / move disjoint books | 1.49 [1.27, 2.33] | 1.45 [1.29, 1.87] |
| Uniform | Sparse DAG / inline singleton levels | 1.10 [0.93, 1.16] | 0.96 [0.77, 1.19] |
| Shared accounts | Original partition / coarse partition | 2.37 [2.28, 2.50] | 2.17 [1.73, 2.41] |
| Hot book | Original optimistic / sparse optimistic | 4.55 [3.96, 5.53] | 4.37 [4.14, 6.00] |
| Hot book | Sparse DAG / inline singleton levels | 8.44 [7.12, 9.28] | 7.16 [5.85, 8.59] |
| Uniform | Sequential / moved disjoint books | 0.23 [0.20, 0.27] | 0.24 [0.21, 0.29] |
| Uniform | Sequential / adaptive | 0.98 [0.85, 1.04] | 1.01 [0.81, 1.27] |
| 256-command blocks | Sequential / adaptive | 0.45 [0.42, 1.16] | 0.41 [0.38, 0.47] |

![Measured contributions for six isolated changes over five workloads in the primary and independent runs](analysis/ablations.svg)

## What changed the measured cost

**State copying.** The supplemental allocation panel used the same nine diagnostic inputs before and after each intervention. On uniform traces, sparse optimistic projection reduced the median requested allocation volume from 27.61 to 4.66 MiB and calls from 116,425 to 21,017. Sparse DAG projection reduced volume from 22.34 to 4.73 MiB. Both independent allocation medians reproduced. At four workers the original and sparse optimistic arms each retried a median of 469 commands on uniform traces and 980.5 on hot traces. The gains accompanied smaller individual projections with the same conflict behavior. Requested volume sums allocator traffic, including reallocations, over one replay. [Primary allocation observations](primary/postalloc/observations.jsonl.gz) · [Independent per-seed bytes and median calls](independent/postalloc/comparison.json)

**Dependencies and worker scheduling.** All parallel methods reuse a Rayon pool over the trace. The hot-book DAG usually exposed a single ready command. Direct execution of singleton levels reduced the median number of worker dispatches from 1,382 to 83.5 per replay. The same intervention had an inconclusive uniform-book effect. In the primary four-worker uniform run, private projection work occupied about 3.5% of the total worker-time budget for sparse optimistic execution and 3.4% for sparse DAG execution. This measure divides accumulated private-work wall time by elapsed time times worker count. It excludes serial planning, host-side commits, retries and direct execution. [Per-method stage and path counters](analysis/counters.csv) · [Original phase profiles](profile/observations.jsonl.gz)

**Planning and ownership.** With shared accounts, the original and coarse partition proofs both routed all 1,536 commands to sequential execution. The cheaper proof reduced median planning time from 810 to 35 microseconds over the trace. Moving book ownership added little under that fallback. With disjoint accounts on uniform traces, moving books after the same proof reduced requested allocations from 2.29 to 1.06 MiB and replay time by a factor of 1.49. The four-worker method still took about four times the direct sequential time. [Method counters](analysis/counters.csv) · [Allocation comparison](independent/postalloc/comparison.json)

**Adaptive selection.** The predeclared heuristic chose direct execution for every 16- and 64-command block and partitioned every uniform 256-command block at four workers. The 256-command result rejects the assumption that this block size was enough to amortize coordination in this workload. The independent adversarial fixture also exercised a successful ownership transfer, a collateral conflict followed by serial fallback and a return to ownership transfer. [Independent semantic qualification](independent/README.md) · [Worker-scaling estimates](analysis/effects.csv)

![Worker scaling against direct sequential replay across three contention regimes](analysis/scaling.svg)

![Allocation volume and time outside the busiest private worker for the original schedulers](analysis/profile.svg)

## Scope and reproducibility

The profile used three seeds for the original diagnosis. The performance comparison used six separate evaluation seeds on an AMD EPYC 9V74 host with affinity to four logical CPUs and a four-CPU quota. Runs were closed-loop, in-process component replays with an excluded full-trace warm-up. Timing spans block planning, matching, publication, retry/fallback, dispatch and receipt assembly. The primary and independent runs occupied distinct reserved windows on the same cloud instance. Host scheduling variation and the six-seed design limit precision. These synthetic light-weight transactions do not establish a production throughput limit. The first iteration's original timing and finite-window load experiments remain archived. [Original bounded measurements](../../scheduling/primary/manifest.json) · [First-iteration open-loop experiment](../../scheduling/load-primary/README.md)

The primary operator checked exact state and ordered receipts for 840 unique method/worker/workload/seed combinations. The independent operator rebuilt from the frozen source, reran those 840 cases and checked 112 further combinations against a separate wealth-based model. Both timing panels contain 1,680 complete rows, and both allocation panels contain 90. Eleven deterministic path counters and every input, initial state, final state, ordered receipt digest and realized command count agreed across the paired timing runs. Raw rows record per-block timings and execution counters. Manifests record the release commit, binary identity, affinity, quota and clock context. [Primary semantic checks](primary/check/observations.jsonl.gz) · [Primary timing rows](primary/ablation/observations.jsonl.gz) · [Primary timing manifest](primary/ablation/manifest.json) · [Independent reproduction](independent/README.md)

From the integrated repository root, the following command rebuilds the two primary tables and three figures. Python requires NumPy and Matplotlib. The independent reducer also publishes seed-level ratios, bootstrap bounds and a comparison of requested allocations.

```sh
dir=results/iteration2/scheduler
python3 -B experiments/scheduling/iteration2/analyze.py \
  "$dir/primary/ablation/observations.jsonl.gz" \
  "$dir/independent/ablation/observations.jsonl.gz" \
  "$dir/profile/observations.jsonl.gz" /tmp/scheduler-figures
```

[Independent reducer and reproduction commands](independent/README.md)
