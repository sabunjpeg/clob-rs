# Why did C fall behind at 4.92 blocks/s?

Issue [#95](https://github.com/sabunjpeg/clob-rs/issues/95) follows the
[original four-validator study](../../../docs/iteration3-findings.md). The
original 3.28 blocks/s saturated service observation motivates a causal test.
The pinned research chain selected a 300 ms next-round vote pace. A 4.92
blocks/s publisher offers one block every 203.25 ms. A timer-limited pipeline
predicts growing delay before voting, near-linear movement of saturated
inter-block time with the configured pace, and a lower backlog for shorter
paces even with the original round timeout held fixed. Keeping all file and
signature paths active tests whether their cost forces the original plateau.

## Paired experiments

Start each collection with fresh keys, four separate processes and private
persistent directories on the same four-CPU affinity. Use the previous
release binaries, native CLOB library, receipt and state model, durable WAL,
ordered plus three-height-delayed finality proof, prelude and release clock.
Keep 32 real commands and 16 fills per nonempty block. Register the following
arms before collecting their new measurements.

| Configuration | Vote pace | Pacemaker delta | Base round timeout |
| --- | ---: | ---: | ---: |
| Original B HotStuff-family release | per B implementation | 50 ms | per B implementation |
| Original C MonadBFT release | 300 ms | 50 ms | 500 ms |
| Research C controls | 100, 200, 300, 400 ms | 50 ms | 300, 400, 500, 600 ms |
| Research C with longer delta | 100, 300 ms | 100 ms | 500, 700 ms |

Upstream sets the base round timeout to vote pace plus four times delta in
this harness. The 100/100 ms and 300/50 ms arms match that timeout. Delta and
vote pace also affect acceptable block timestamps. Clock bounds may differ
between arms. The independent analysis checks actual round changes and
sources of vote dispatch. We interpret clean direct-successor rounds
separately from recovery or missed rounds. The 300/50 ms research arm controls
for hooks and rebuilding; its profiling output is disabled.

Use primary seeds 911 and 929 and a fresh independent seed 1451. Give each
of the 24 runs at 4.92 blocks/s eight prelude and 60 measured heights.
Separately use the same seed 1499 in four 48-height, 24 blocks/s capacity
probes. Estimate service from third-validator verified H12 through H40.
Keep these estimates separate from finite offered-window throughput. Profile
300/50 and 100/50 on seed 911 under the 4.92 offer as a separate two-run
diagnostic. Capture CPU, WAL and ledger publication, proposal preparation,
state processing and timer handling. Profile measurements cover the
instrumented boundaries; sums across the four processes are concurrent work.
Finite workload shutdown may leave a partial last profiler interval.

The runner freezes exact shuffled order in each plan. Generate fixtures before
timing. Keep failures and capture their extent. Reuse the established
scheduled-to-third-verified p95 and finite-window pass criteria. Report paired
effects, backlog growth, rate, timer evidence and the prior study's
independent-seed reproduction. Verify fresh signed ordering and D=3 results
offline, with a second analyst examining the causal evidence. Single-host
results depend on the tested implementation, timing configuration and file
system. This experiment does not estimate production-network protocol limits.

## Repeating the live experiment

The original, rebuilt and native binaries used here are identified in the
[qualification receipt](../../../results/iteration4/profile-qualification/build.json)
and [iteration-three release receipt](../../../results/iteration3/monad-consensus/release/build.json).
The [profiler instructions](../profile/README.md) describe staging the pinned
upstream checkout and applying the explicit vote-pace configuration. The same
rebuilt validator runs every C parameter intervention. The controller records
each process's actual pace at startup.

From a committed checkout, supply absolute paths for the two original releases,
the controlled C release and the native library. The runner as executed was
`e33c794` and the controlled runtime source was `f194e89`. On a new host, a
source rebuild with different build paths or toolchains can yield different
binary fingerprints. For that replication, prepare a JSON object with the
three locally built SHA-256 values keyed by `hotstuff`, `monad`, and `library`.
Pass its path via `--reference-hashes` and retain the new build receipt. The
default checks the published binary fingerprints.

```bash
driver=experiments/iteration4/attribution/campaign.py
study=$(mktemp -d)
args=(--out "$study/runs" --inputs "$study/inputs" --profiles "$study/profiles"
      --hotstuff "$HOTSTUFF" --monad "$MONAD_ORIGINAL" --shadow "$MONAD_CONTROLLED"
      --library "$NATIVE_LIB" --shadow-revision "$CONTROLLED_SOURCE")
for panel in primary repeat capacity profile; do
  python3 -B "$driver" "$panel" "${args[@]}" --prepare
done
for panel in primary repeat capacity profile; do
  taskset -c 0-3 python3 -B "$driver" "$panel" "${args[@]}"
done
```

The [offline evidence instructions](evidence.md) rebuild the reported results
directly from the public archives, without running another timed network.
