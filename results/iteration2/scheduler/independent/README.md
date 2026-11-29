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
