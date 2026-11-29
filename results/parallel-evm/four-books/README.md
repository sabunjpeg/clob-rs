# Matched four-book cloud pilot

The native static partitioner completed more commands per second than PEVM with four execution workers on all three workloads. The relative size depended on workload and scheduler. Each ratio below is the median of six within-seed native/PEVM throughput ratios. The intervals resample paired seeds; the separate rerun uses the same six workloads. All 126 primary observations and all 126 independent observations agreed on trace, initial/final state, ordered receipts, business counts and EVM gas. [Protocol](../../../docs/parallel-evm-markets.md) · [Figure](four-books.png) · [All estimates](methods.csv) · [Paired ratios](ratios.csv)

| Workload | Native static, 4 workers (commands/s) | PEVM, 4 workers (commands/s) | Paired native / PEVM and 95% interval | Independent ratio |
|---|---:|---:|---:|---:|
| Uniform market selection | 318,705 | 41,942 | 8.03× [6.59, 8.45] | 7.20× |
| Hot market | 458,605 | 27,746 | 17.18× [14.56, 23.80] | 15.60× |
| Shared owners | 1,131,890 | 36,748 | 31.11× [25.08, 31.75] | 27.68× |

The shared-owner result needs the scheduler's fallback rule for interpretation. On these same six shared-owner traces the native partitioner's conflict check sent all 1,536 commands per trace through canonical serial execution. Native static reached 38% of native sequential throughput there and 12% on uniform inputs in the primary run. The native DAG sensitivity method reached 37,074, 19,988 and 32,455 commands/s on uniform, hot and shared inputs, respectively. A native runtime alone did not guarantee the fastest scheduled result. [Matched scheduler counters](../../scheduling/primary/observations.jsonl)

PEVM's median four-worker throughput relative to sequential PEVM was 0.88× for uniform, 0.60× for hot and 0.75× for shared inputs. The independent uniform measurement reached 1.05×; that scaling direction changed on repetition. Hot and shared remained below 1×. These are brief in-memory command replays with four CPUs on a shared host. They measure implementation and scheduling costs together. They do not estimate sustainable chain throughput or finality.

## Reproducibility

The original and independent timing drivers ran at `da895db4a7edbc78587ece021727215aa1dc2738`, with identical measured binary hashes. The shared ABI helper and trace generator were frozen from `4af83da915cde306bc67fc62cbd48efc2e589dbf`. The deployed Solar-compiled runtime SHA-256 was `542bce3d18e2cd3d38702c0b47bf9ac3c73af3716c0358e229ffa99e9b1a1945`. Setup, warm-up and correctness stayed outside the full-batch critical path. Each raw record contains 24 per-block times. Each manifest identifies the exact input code and measured binaries. [Original observations](primary/observations.jsonl) · [Independent observations](replication/observations.jsonl) · [Primary manifest](primary/manifest.json) · [Independent manifest](replication/manifest.json)

The primary correctness gate checked 214,196 transactions, including getter calls, across 30 generated profiles/seeds and a directed two-market shared-collateral trace. An independent gate checked 214,187 transactions across the same 30 generated traces and a distinct three-market max-width fixture. The independent gate used a fresh native oracle binary whose SHA differs from the primary binary; all common canonical results agree. The pinned PEVM, compiled artifact, ABI and generator hashes agree across the two gates. No sequential fallback occurred in the PEVM qualification calls. [Primary qualification](qualification/observations.jsonl) · [Independent qualification](independent-qualification/observations.jsonl) · [Independent fixture](independent-qualification/fixture.json)

To regenerate the tables and figure, use Python 3.12, NumPy and Matplotlib, then run from the repository root.

```bash
python3 experiments/parallel-evm/four_book_summary.py \
  results/parallel-evm/four-books/primary results/parallel-evm/four-books/replication \
  results/parallel-evm/four-books
```
