# Unseen-seed BAL and scheduler measurements

Three fresh workload seeds (1009, 1013 and 1019) reproduced the isolated BAL-generation overhead and the advantage of smaller speculative projections over their original implementations. These are additional synthetic workloads on the same AMD EPYC 9V74 four-CPU host. The ranges below are the smallest and largest of three paired seed ratios. [Preregistered design](../../../experiments/iteration3/holdout/PROTOCOL.md) · [Environment](environment.json)

## Reth block access lists

The first 128-command Amsterdam transaction stage took a median 1.21× as long with BAL recording enabled (range 1.20–1.22×). Validating that same payload with Amsterdam's default receiver took 1.33× the serial receiver time (1.03–1.37×). The median encoded BAL grew from 15,147 bytes at 32 commands to 38,952 at 128. Builder plus default receiver on the repeated 128-command sibling took 1.40× the Osaka builder plus serial receiver (1.15–1.66×). That last comparison includes fork rules, validation and wire carriage, and its direction varied between the two earlier collections. [All BAL ratios](analysis/bal.csv) · [Prior six-seed findings](../../iteration2/bal-independent/README.md) · [Six complete fork pairs and signed payload archives](bal)

## Native scheduling

Each of 42 method/workload/seed cells matched the independent wealth-and-pledges model on full state and every ordered receipt. The 84 separate timing observations include two warmed release processes per cell. Each paired seed ratio uses the median of those two elapsed times. [Exact-output controls](scheduler-check) · [Measured rows and manifest](scheduler) · [All scheduler ratios](analysis/scheduler.csv)

| Ratio of elapsed time | Uniform median (range) | Hot-book median (range) |
| --- | ---: | ---: |
| Original optimistic ÷ sparse optimistic | 2.09× (1.51–3.37) | 3.94× (3.66–5.38) |
| Original DAG ÷ sparse DAG | 1.90× (1.32–2.39) | 2.35× (1.74–2.69) |
| Sparse DAG ÷ inline singleton levels | 1.30× (0.84–1.38) | 7.01× (6.70–7.60) |
| Sequential ÷ adaptive | 0.96× (0.76–1.23) | 1.01× (0.90–1.05) |

Sparse optimistic execution at four workers achieved a median of 0.039× sequential throughput on uniform and 0.041× on hot workloads. The 64-command block size selected direct execution in the adaptive path. [Scheduler background and limits](../../iteration2/scheduler/README.md)

## Reproduce

Build the four BAL artifacts and Python environment using the archived protocol, and obtain the matching scheduler release from its source in the measurement manifest. The recorded drivers used the identical four BAL artifact hashes and exact scheduler release carried over from the previous iteration. The Linux commands below use a committed checkout, fresh output directories and four-CPU affinity. Supply absolute paths through the named variables. Reserve the host for the two measurement commands. [BAL build instructions](../../../docs/iteration2-bal-protocol.md) · [Scheduler release identity](scheduler/manifest.json) · [Exact BAL invocation and hashes](bal/manifest.json)

```sh
driver=experiments/iteration3/holdout
taskset -c 0-3 python3 -B "$driver/scheduler.py" check "$SCHED_BIN" /tmp/holdout-check
taskset -c 0-3 "$BAL_PY" -B "$driver/bal.py" --reth "$RETH_BIN" --core "$BAL_CORE" --compiled "$COMPILED_JSON" --native "$BAL_NATIVE_BIN" --out /tmp/holdout-bal
taskset -c 0-3 python3 -B "$driver/scheduler.py" measure "$SCHED_BIN" /tmp/holdout-scheduler --qualified /tmp/holdout-check
"$BAL_PY" -B "$driver/analyze.py" /tmp/holdout-bal /tmp/holdout-check /tmp/holdout-scheduler /tmp/holdout-summary
```

To regenerate the published tables directly, pass the archived directories instead.

```sh
p=results/iteration3/holdout
"$BAL_PY" -B experiments/iteration3/holdout/analyze.py "$p/bal" "$p/scheduler-check" "$p/scheduler" /tmp/holdout-summary-from-archive
```

The independent BAL reviewer additionally recovered the same Ethereum signer from all 580 distinct transactions across these archives and replayed all six native status and fill projections. The independent scheduler reviewer compared all 42 exact-output cases and 2,016 captured block intervals with a second reconstruction of each of the 36 seed ratios. [Signed-transaction replay](analysis-independent/bal_review.json) · [Independent scheduler audit](../holdout-audit/README.md)

```sh
"$BAL_PY" -B experiments/iteration3/holdout/bal_review.py results/iteration3/holdout/bal "$BAL_NATIVE_BIN"
```
