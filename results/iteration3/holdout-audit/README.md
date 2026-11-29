# Independent scheduler holdout audit

At the submitted holdout head `ff74d7e`, I regenerated all six unseen input traces and replayed all seven methods per trace in a clean checkout. Every complete economic state and every ordered receipt matched the separately implemented wealth-and-pledges model, and the corresponding digests matched both archived timing repetitions. The measured executable matched the earlier ablation's pinned SHA-256. I reconstructed the full order of 42 qualification cells and 84 timed cells from seed 39729, including the randomized order within each group. All 2,016 block timing intervals were positive and fell within their trace-level wall time.

All 36 seed-level ratios and all 12 reported three-seed medians and ranges matched the published CSV. Sparse optimistic and sparse DAG were faster than their respective original methods on every tested seed in both workload families. The adaptive-versus-sequential median was near parity on both families and individual seed ratios crossed one. These values summarize paired closed-loop in-memory elapsed times for the measured release on one cloud allocation. The new executions here independently verify correctness. The claimed timings are audited from the original records. [Detailed checks](scheduler.json) · [Source timings](../holdout/scheduler/observations.jsonl) · [Published table](../holdout/analysis/scheduler.csv)

```sh
taskset -c 0-3 python3 -B experiments/iteration3/holdout-audit/scheduler.py \
  /path/to/archived/clob-schedule /tmp/independent-scheduler-audit.json
```
