# One-book optimized replay

Both clients reproduced the native initial-state, final-state and ordered receipt hashes in all 36 primary and 12 independent measurements. Each method processed the same 10,000-command trace using the frozen [timing protocol](../../../docs/parallel-evm-pilot.md). The host exposed a four-CPU cgroup quota and a 16 GiB memory limit. Every timed child used CPUs 0–3. The contract had a single prevalidated EVM sender and one market.

| Trace | Native static, 4 workers | PEVM, 4 workers | Independent native / PEVM |
|---|---:|---:|---:|
| Balanced | 172,528 commands/s | 34,328 commands/s | 184,291 / 35,573 commands/s |
| Cancellation-heavy | 105,374 commands/s | 32,646 commands/s | 103,931 / 41,781 commands/s |

The primary values are medians of three fresh same-input repetitions. Both clients' sequential methods were faster than their respective four-worker methods. The native partitioner spent scheduling and state-projection work on one runnable market partition. PEVM incurred speculative scheduling and ordered state application with a shared sender nonce and shared book. The observed timings quantify the whole methods; they do not separately attribute each overhead. The fixed seed and short runs limit inference to these archived workloads. Batch times include business-rejected commands by definition; these two archives happened to realize zero rejections.

[Figure](one-book.png) · [Summary with observed ranges, paired speedups and batch tails](summary.csv) · [Primary raw records](primary/observations.jsonl) · [Independent raw records](replication/observations.jsonl)

Generate the figure and table with Python 3 and Matplotlib 3.10 from the repository root.

```bash
python3 experiments/parallel-evm/one_book_summary.py \
  results/parallel-evm/one-book/primary results/parallel-evm/one-book \
  --replication results/parallel-evm/one-book/replication
```
