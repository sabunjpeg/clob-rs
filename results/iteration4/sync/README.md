# Direct synchronization syscall measurements

During the 12.195-second offer window at 4.92 blocks/s, at least one of the four C validators had a synchronization syscall in flight for 2.512 seconds (20.60%). The four B validators had such a call in flight for 0.185 seconds (1.52%). These are unions of measured syscall intervals on one loopback host. C's per-validator occupancy averaged 6.20%, compared with 0.42% for B. The clock starts at the scheduled H9 release, after the eight-height prelude. [Protocol](../../../experiments/iteration4/sync/PROTOCOL.md) · [Per-thread reconstruction and full summaries](syscalls.csv)

| Original release | fsync | fdatasync | Pooled successful p50 / p95 | Sum of call durations | Time with any validator syncing |
| --- | ---: | ---: | ---: | ---: | ---: |
| B | 264 | 0 | 640 / 1,573 µs | 206.270 ms | 184.866 ms |
| C | 1,798 | 6,275 | 345 / 632 µs | 3,063.982 ms | 2,511.602 ms |

Across the four individual B validators there were 65–68 measured calls, with p95 durations of 1,192–2,087 µs and wall occupancy of 0.34–0.49%. C validators made 2,005–2,035 calls, with p95 durations of 596–657 µs and occupancy of 6.08–6.29%. No traced synchronization syscall failed. Extending the window through third-validator verification of H68 gives 260 calls and 1.51% cluster occupancy for B, and 10,998 calls and 20.68% for C. B completed its drain shortly before the offer window ended. The reducer retains calls recorded during shutdown within the fixed offer window. [Traces and signed histories for B](B.tar.zst) · [Traces and signed histories for C](C.tar.zst)

## Tracing changed the observed consensus timing

The traced B verification p95 was 1.049 s, compared with 1.037 s for the untraced seed-911 control. Both verified all 60 measured heights by the offer horizon. C's traced verification p95 was 4.429 s and 42 heights completed by the horizon. Untraced C had a 7.369 s p95 and 35 completions. The trials used the same original executable, native library, input bytes, 50 ms pacemaker delta, 300 ms configured C vote pace, four-CPU affinity and release schedule. Each received fresh validator keys. The trace affects process scheduling, and a single pair cannot separate its effect from other run-to-run differences. The controlled vote-pace experiment uses the untraced and low-overhead samples for latency attribution. [Matched control clocks and workload checks](controls.json)

In both C runs, all H9–H68 canonical proposals followed their parents in consecutive certified rounds, with zero measured timeout senders. Mean proposal spacing was 255.6 ms traced and 302.8 ms untraced. Mean spacing between consecutive outbound aggregate-QC witnesses over H9–H68 was 254.7 and 302.8 ms respectively. Ten of the traced proposal intervals were shorter than 200 ms. The shortest untraced interval was 295.7 ms. At H9 release, both runs had six scheduled heights awaiting third verification, counting the newly released height and prelude. By H68 these counts were 19 and 26. At their respective p95 heights, the measured release-to-admission intervals were 3.209 and 5.861 s. [Per-quarter spacing, release backlog and exact p95 decomposition](C-cadence.json)

Individual traced validators kept at least 302.18 ms between consecutive observed canonical votes (median 306.34 ms). Their untraced counterparts kept at least 301.41 ms (median 302.36 ms). Of the 60 measured traced heights, 42 had three distinct observed standalone voters and 18 had four. Untraced C had three at two heights and four at 58. The production timer handler sends the ready vote even if its target round differs from the timer event's round. The source WAL inputs show that 41 of 198 traced votes were sent on the prior round's timer and 157 on their matching timer. Untraced C sent 2 of 238 on the prior timer, 235 on their matching timer and one on a consensus message. The resulting three-vote quorum could advance more frequently than a single validator voted. The records identify these differences in participation and dispatch, without establishing why the two fresh networks followed different schedules. [Pinned timer handler](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-consensus-state/src/lib.rs#L1163-L1180)

## Evidence and reproduction

The measurement-source commit was `967b4ba29552fd7f86f66d01ae42b50e69464c1e`. The two raw archives include 48 B and 28 C per-thread trace files, clock anchors, all eight validator PID and executable bindings, release observations and public signed evidence. Both four-node deployments confirmed the 68-height input through its H+3 anchor, with 2,176 commands and 1,088 fills. B's verifier checked 72 distinct aggregate signatures. C's verifier checked 243 vote signatures, 72 QCs, 73 round signatures and the startup timeout certificate. The campaigns used intact networks throughout. [B proof report](B-proof.json) · [C proof report](C-proof.json)

A second analyst independently reconstructed every one of the 60 method, validator and window combinations from the raw traces, matching all 660 checked scalar fields and the traced and untraced verification endpoints. Their independent WAL decoding confirmed all 41 prior-round timer events in traced C and the 2 prior-round events and 1 message-triggered vote in the control. [Independent interval sweep](../../../experiments/iteration4/independent/sync_check.py) · [Independent vote timing reconstruction](../../../experiments/iteration4/independent/sync_cadence.py)

The bracketing measurements of realtime and monotonic clocks were at most 1.662 µs wide. The two within-run offsets changed by −270 ns in B and −255 ns in C. B stopped all validators 26.363 ms before its fixed offer horizon. To interpolate that one boundary, the reducer uses B's pre-shutdown anchor and the following C startup anchor on the same host. The latter lies 167.880 ms after the B horizon. The two traced windows otherwise use each trial's own anchors. Future collections record an extra anchor after both shutdown and the horizon. The visible 1 µs resolution of strace and the sampled clock mapping limit interval precision.

From the integrated research checkout, restore the untraced stock controls and the input using the [attribution study instructions](../../../experiments/iteration4/attribution/evidence.md). Use the pinned Python decoder environment described there for the consensus cadence cross-check. These commands restore the diagnostic bytes in a fresh directory and compare all reconstructed results.

```sh
d=results/iteration4/sync
impl=experiments/iteration4/sync
scratch=$(mktemp -d)
for arm in B C; do
  name="$arm.tar.zst"
  actual=$(sha256sum "$d/$name" | cut -d' ' -f1)
  expected=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["sha256"])' "$d/$arm.archive.json")
  test "$actual" = "$expected" || exit 1
  tar --zstd -xf "$d/$name" -C "$scratch" || exit 1
done
python3 -B "$impl/reduce.py" "$scratch" "$UNTRACED/primary" "$scratch/summary"
cmp "$d/syscalls.csv" "$scratch/summary/syscalls.csv"
cmp "$d/controls.json" "$scratch/summary/controls.json"
python -B "$impl/cadence_compare.py" "$scratch/C" "$UNTRACED/primary/911-C-stock" > "$scratch/cadence.json"
cmp "$d/C-cadence.json" "$scratch/cadence.json"
python3 -B experiments/consensus/verify_trial.py "$scratch/B" "$UNTRACED/inputs/911-68-32" "$B_CHECK" > "$scratch/B-proof.json"
python -B experiments/iteration3/c-audit/audit.py "$scratch/C/certificates" "$UNTRACED/inputs/911-68-32" "$C_CHECK" > "$scratch/C-proof.json"
for arm in B C; do
  python -c 'import json, sys; a, b = sys.argv[1:]; assert json.load(open(a)) == json.load(open(b))' \
    "$d/$arm-proof.json" "$scratch/$arm-proof.json"
done
```
