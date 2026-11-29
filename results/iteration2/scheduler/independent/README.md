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
