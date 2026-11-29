# Native scheduler redesign and ablation

## Diagnostic decision before changing the architecture

The original schedulers already reuse one Rayon pool for each trace. A worker can nevertheless be idle between short ready waves. We instrumented the original code at `b10a0c5` on diagnostic seeds 71, 73 and 79. The uniform, shared-account and hot-market inputs each contain 1,536 commands in 64-command blocks. All original methods were observed at one and four workers (sequential at one). A release build with counters/timers collected phase times. A separate release build counted allocation and reallocation requests and requested bytes across threads. Generation, warm-ups and verification were excluded. Allocation volume measures cumulative traffic. Worker phase durations overlap one another. Serial publication includes any retried projection. The portion of pool wall time beyond its busiest worker's private projection time includes task dispatch, synchronization, scheduling, clock instrumentation and idle gaps.

For the uniform four-worker scenario, the median of the three diagnostic seeds showed 441,579 live-order plus consumed-ID entries copied by optimistic execution and 339,670 by the dependency scheduler. Requested allocation volume was 27.6 and 22.3 MiB respectively, against 0.27 MiB for sequential execution. Pool time beyond the busiest worker's private projection time accounted for 58% and 55% of trace wall time. Static partitioning used 2.82 MiB and spent 23% on planning. The shared-account static method spent 62% of its time planning and then serialized every command. The hot optimistic method copied 1.54 million entries. These observations motivate the following interventions. [Raw profiling rows](../../results/iteration2/scheduler/profile/observations.jsonl.gz)

1. Compare the original optimistic and dependency paths with a single-command projection that copies the price-crossing maker prefix and actual relevant accounts, publishes only changed orders/accounts and the accepted ID, and validates all reads against versions before atomic publication. Preserve canonical retry and the existing dependency graph. A candidate matcher prefix ending at a self order or overflow must preserve existing rejection precedence and atomicity.
2. Isolate synchronization in the dependency scheduler. Retain the original graph and persistent pool, then execute singleton ready levels directly against canonical state. Parallel multi-transaction levels use the same partial projections. Count dispatches and avoided singleton barriers.
3. Isolate static planning from state copying. Replace per-command conflict sets with one conservative union per active book over live maker owners, submitting owners and addressed IDs. Fall back when any resource overlaps between books. First keep the original full projections. Then transfer each proven disjoint book into its worker, execute with its account subset, and merge only its owned ledger entries and accepted IDs. Both arms use the same conservative rules.
4. Isolate adaptive selection. Choose sequential execution for one worker, blocks shorter than 128 commands, or blocks with at least 75% of submissions in one book. Otherwise try the validated disjoint-book method. The cutoffs are fixed before comparative evaluation. Sixty-four-command blocks often paid more to dispatch than to execute. Uniform 256-command blocks assign four times as many commands per dispatch opportunity. Report both selection directions and any protection-triggered fallback. Timing includes the policy decision. This is a workload heuristic.

## Frozen comparison matrix

Pair the same generator, genesis and ordered traces as iteration one across all five original scenarios and seeds 41, 43, 47, 53, 59 and 61. Measure the direct sequential baseline and each old and new parallel arm at one, two and four workers. Randomize cell and method order; repeat each paired trace/method cell twice in fresh processes with one excluded full-trace warm-up per invocation. Require prior exact state/receipt equivalence, then check every measured semantic digest against the direct oracle. Comparative release builds omit the two profiling features and retain the common per-block clocks and scheduler counters. Record raw block times, realized counts, planning/retry/fallback/selection counters, source, binary, affinity and cgroup limits. Compare median elapsed time over the two repetitions for each seed. For inference within an intervention or reference pairing, take the median of the six paired speedups and bootstrap six paired seeds with replacement (10,000 resamples, seed 20261130). Compare separate clean reproduction effects. This evaluation concerns closed-loop component replay on a shared cloud host.

The supplemental post-change mechanism check compares allocator traffic on the same three diagnostic seeds and three scenarios. It runs the sequential control and every original or new arm at four workers (sequential at one), for 90 observations. The feature build counts allocation and reallocation requests across the whole replay, including instrumentation overhead. Compare allocations within this instrumented panel. The causal performance comparisons use the separate uninstrumented release binary. Only allocation counters and semantic identities enter the supplemental analysis.

## Reproduction and timing boundaries

Issue #63 tracks the second-iteration scheduling experiments. The mutable analytical code never participates in the measured transition. Check out the profiling source for the original diagnosis, then use separate checkouts of the final measured source and the evidence branch. The first CLI argument to `postalloc.py` selects build or run, and its second argument identifies the clean measured checkout. Build the allocation diagnostic first, then restore the ordinary release binary before the ablation grid. The allocation executable is retained under a different name.

```sh
# At b10a0c59441ee04fb7ab83698fc517287556ef43
python3 experiments/scheduling/iteration2/profile.py build /tmp/unused
python3 experiments/scheduling/iteration2/profile.py run /tmp/original-diagnostic

# From a checkout containing postalloc.py, given an immutable checkout at 39f729d
python3 experiments/scheduling/iteration2/postalloc.py build /path/to/measured-checkout
cd /path/to/measured-checkout
python3 experiments/scheduling/iteration2/ablate.py build
python3 experiments/scheduling/iteration2/ablate.py check /tmp/ablation-check
python3 experiments/scheduling/iteration2/ablate.py measure /tmp/ablation-primary
python3 /path/to/evidence/experiments/scheduling/iteration2/postalloc.py run \
  /path/to/measured-checkout /tmp/ablation-alloc
```

A projection publishes only after its originating-world identity and all observed resource versions validate. The sparse path uses the original v1 matcher on a private price-crossing prefix. Incoming ID, taker account, touched maker accounts, book version and resting priority are included. The book version also protects the absence of a better price or earlier maker. Rejection leaves the full world unchanged. Accepted changes publish only the modified order records, account deltas, priority and consumed ID. The static ownership path conservatively proves book, account and ID disjointness before moving existing book trees. All submitting owners and all resting owners in active books are included. The proof can safely serialize some nonoverlapping calls. Publication reconstructs ordered receipts and invalidates outstanding projections. Neither the projection scheme nor the fallback changes asset ownership, settlement, transaction ordering or rejection reasons.

The original and new release methods run within identical process affinity, quota, trace, warm-up and in-memory measurement boundaries. Rayon workers persist across all blocks, and the caller can work during planning and publication. The worker-time ratio reports only measured private work, relative to elapsed time times worker count. It excludes main-thread direct execution and retries. Heuristic thresholds were fixed using the diagnostic observations and evaluated on separate seeds. The numerical findings apply to the four-book, 1,536-command synthetic traces. Shared-cloud timing, small samples, inexpensive transactions and finite collateral limit external validity.

[Measured results, figures and archived rows](../../results/iteration2/scheduler/README.md)
