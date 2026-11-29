# Independent scheduler replication

## Diagnostic profile

A clean checkout of `b10a0c59441ee04fb7ab83698fc517287556ef43` built each of the two diagnostic binaries independently. The raw replication contains 126 rows. Each semantic result and every deterministic path/copy counter in the primary and independent run matched. Allocation counts and worker clocks have different measurement boundaries and were collected in separate feature builds. The comparison reports worker-phase durations as sums across participating workers. Overlap prevents interpreting those sums as fractions of elapsed wall time.

On uniform four-worker workloads the median speculative executor copied 103,387 live order records and 338,192 consumed-ID entries and requested 28,928,264 bytes. For the same trace lengths sequential execution requested 280,080 bytes. In the repeat, clone and ledger preparation summed to 17.29 milliseconds of worker/retry phase time, while execution and read-set recording summed to 1.62 milliseconds. Those observations motivated smaller projections. In the original profile, revisions and effects are located under `results/iteration2/scheduler/profile/`. The predeclared ablation retains an original control method and the same receipt/economic checks per cell.

```sh
git worktree add --detach /tmp/dsr2-profile b10a0c59441ee04fb7ab83698fc517287556ef43
(cd /tmp/dsr2-profile && python3 -B experiments/scheduling/iteration2/profile.py build /tmp/unused)
# Reserve the machine for this command.
(cd /tmp/dsr2-profile && python3 -B experiments/scheduling/iteration2/profile.py run /tmp/dsr2-profile-repeat)
python3 -B experiments/scheduling/review/profile_comparison.py results/iteration2/scheduler/profile /tmp/dsr2-profile-repeat
```

[Raw profile observations](profile/observations.jsonl.gz) · [Run manifest](profile/manifest.json) · [Paired diagnostic summary](profile/comparison.json)

## Semantic qualification of the redesigned schedulers

All 840 combinations of five workloads, six seeds and 28 method/worker settings matched the sequential full state and each ordered receipt. The sequential state, receipts, initial state, realized counts and input bytes matched the original archived observations.

The independent model tracks total wealth and subtracts each account's resting-order pledges to compute available funds. Four more inputs exercised nine rejection reasons, partial fills, cancelled and reused IDs, and cross-market use of newly credited funds. In the 2,048-command input, two of its four blocks had disjoint mutable books and collateral. At two and four workers the adaptive method took ownership of the two disjoint blocks and routed both conflicting blocks to sequential execution, covering 1,024 commands in each path. At one worker it selected sequential execution for all four blocks. The 112 method/worker/input combinations matched the model's final state and every receipt.

```sh
git worktree add --detach /tmp/dsr2-ablation 39f729d987c9cf33a2eaa114e9e207feeae5f7ba
python3 -B experiments/scheduling/iteration2/postalloc.py build /tmp/dsr2-ablation
(cd /tmp/dsr2-ablation && python3 -B experiments/scheduling/iteration2/ablate.py build)
python3 -B experiments/scheduling/review/verify_optimized.py /tmp/dsr2-ablation /tmp/dsr2-oracle.json seq static occ dag static-coarse static-move occ-sparse dag-sparse dag-inline adaptive
(cd /tmp/dsr2-ablation && python3 -B experiments/scheduling/iteration2/ablate.py check /tmp/dsr2-check)
```

[Independent reference observations](qualification/independent-oracle.json.gz) · [Archived workload observations](qualification/archived-matrix.jsonl.gz) · [Qualification manifest](qualification/archived-matrix-manifest.json)

## Timing and allocator replication

The independent build measured all 1,680 uninstrumented randomized cells and 90 allocation diagnostics in two consecutive exclusive runs. Both matrices have complete semantic agreement with their primary run. All 11 deterministic execution counters in each uninstrumented row matched across runs. The observations are closed-loop component timings on the recorded host. The allocation diagnostic measures cumulative requested bytes over replay.

| Four-worker paired effect | Primary | Independent |
| --- | ---: | ---: |
| Uniform, original optimistic ÷ sparse optimistic | 2.47× | 2.52× |
| Uniform, original DAG ÷ sparse DAG | 1.96× | 2.01× |
| Hot book, sparse DAG ÷ inline singleton DAG | 8.44× | 7.16× |
| Shared accounts, original partition ÷ coarse partition | 2.37× | 2.17× |
| Large blocks, sequential ÷ adaptive | 0.45× | 0.41× |

Each estimate first takes the median elapsed time of two repetitions within each seed, then the median of six paired seed ratios. On uniform inputs, sparse optimistic projection reduced the median requested bytes from 28,952,840 to 4,886,016 in both runs. Sparse DAG reduced 23,429,568 to 4,960,832 bytes. At four workers, each of the five replicated point estimates for the sparse optimistic method remained below 0.05× sequential throughput. The independent large-block adaptive estimate was 0.41× with a seed-bootstrap interval of 0.38–0.47×. Its 64-command uniform, shared and hot cases selected direct execution, with point estimates of 1.01×, 1.01× and 1.03× relative to direct execution.

The complete paired effects include every seed ratio and percentile intervals. The independent reducer draws 10,000 sets of six paired seeds with Python's Mersenne Twister seeded at 20261130. The primary analysis uses NumPy's generator with the same seed, so simulated interval endpoints can differ. Point estimates are independent of the generator.

```sh
# With the two release binaries built as above, reserve the host for each run.
(cd /tmp/dsr2-ablation && python3 -B experiments/scheduling/iteration2/ablate.py measure /tmp/dsr2-ablation-repeat)
python3 -B experiments/scheduling/iteration2/postalloc.py run /tmp/dsr2-ablation /tmp/dsr2-postalloc-repeat
python3 -B experiments/scheduling/review/ablation_comparison.py results/iteration2/scheduler/primary/ablation /tmp/dsr2-ablation-repeat /tmp/dsr2-effects.json
python3 -B experiments/scheduling/review/alloc_comparison.py results/iteration2/scheduler/primary/postalloc /tmp/dsr2-postalloc-repeat /tmp/dsr2-allocations.json
```

[Raw ablation rows](ablation/observations.jsonl.gz) · [Timing manifest](ablation/manifest.json) · [Paired effects](ablation/comparison.json) · [Raw allocation rows](postalloc/observations.jsonl.gz) · [Allocation manifest](postalloc/manifest.json) · [Allocation estimates](postalloc/comparison.json)
