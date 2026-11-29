# Direct measurements of validator synchronization syscalls

Run the original B, then the original C release on the same dedicated four-CPU host. Each gets an independent four-validator roster, seed 911, 32 commands per batch, eight prelude heights, sixty measured heights, 4.92 offered blocks/s, overlapping execution, a 50 ms network-delay parameter and a complete drain. The roster remains intact for each trial. These two additional runs are diagnostic. Counterpart untraced observations come from the current attribution study's stock seed-911 runs.

The controller runs the unchanged validator under `strace -D -ff -ttt -T -qq -e trace=fsync,fdatasync`. Key generation runs outside tracing. Each direct child PID, its actual binary, the nonzero tracer PID and its per-thread log are checked before normal shutdown. Raw traces include numeric file descriptors, timestamps, syscall returns, durations and signal events. Descriptor paths and buffer contents are outside the filter. The existing public-evidence export includes signed ordering and native commitments while excluding node key files.

**Windows.** Use the scheduled H9 arrival as start. The offered window ends at the exclusive end of the sixty scheduled intervals. The drained window ends when the third of the four validators locally verifies H68, including D=3 finality. Sort the first local verification timestamp from each validator at H68. Convert monotonic boundaries to the strace realtime clock by linear interpolation using two bracketed cross-clock reads, after launching all validators and before stopping any of them. Report bracket widths and change in clock offset. These two anchor samples cannot reveal a transient realtime step that reverses between them. Absolute strace times and elapsed durations have microsecond display precision.

**Statistics.** Count attempts by syscall entry within each half-open window. Report errors separately. Nearest-rank p50, p95 and summed duration use successful calls entering that window. Clip intervals for occupancy, including calls crossing a window boundary. Sum clipped intervals across threads to measure total concurrent waiting. Independently union overlaps within each validator and across the whole cluster. Cluster occupancy is the fraction of wall time during which any validator has a traced synchronization call in flight. Mean per-validator occupancy divides summed per-node unions by four times wall duration. Overlapping waits cannot be interpreted as sequential contributions to confirmation latency.

**Tracing cost.** Compare traced and untraced H9–H68 scheduled-to-third-verified p95, total time to verified H68 and completions by the offer horizon. Each uses one fresh roster per condition, so realized differences include run-to-run variation. Strace stops and resumes tracees and adds scheduler activity. These durations include waiting inside a traced syscall and can include preemption and tracing cost. They do not identify a specific storage device, durable transaction, or fraction of protocol latency caused by storage. Collectors preserve raw thread logs, checksums, completion events, releases, roster and signed proof material. Run the ordinary B and C cryptographic verifiers on the archived evidence. Reconstruct interval summaries independently.

```sh
d=experiments/iteration4/sync
taskset -c 0-3 python3 -B "$d/collect.py" B "$HOTSTUFF" "$LIBRARY" "$INPUTS/911-68-32" "$SYNC/B"
taskset -c 0-3 python3 -B "$d/collect.py" C "$MONAD" "$LIBRARY" "$INPUTS/911-68-32" "$SYNC/C"
python3 -B "$d/reduce.py" "$SYNC" "$UNTRACED/primary" "$SUMMARY"
```

After completion, check the B public certificates with the locked vote checker and check the C public archive with the locked Monad verifier, using the [independent decoder environment](../../../docs/iteration3-c-design-review.md). The public packer validates relative paths, including numeric syscall trace suffixes. A bundle contains the native event stream, consensus evidence and exact `strace` files for one arm. Generate one inventory row per output and verify its SHA-256 before extraction.

```sh
python3 -B experiments/consensus/verify_trial.py "$SYNC/B" "$INPUTS/911-68-32" "$B_CHECK" > "$SUMMARY/B-proof.json"
python -B experiments/iteration3/c-audit/audit.py "$SYNC/C/certificates" "$INPUTS/911-68-32" "$C_CHECK" > "$SUMMARY/C-proof.json"
for arm in B C; do
  python3 -B experiments/iteration3/comparison/archive.py "$SYNC/$arm" "$SUMMARY/$arm.tar.zst" > "$SUMMARY/$arm.archive.json"
done
```

For the collected B trial, the fixed offer ended after shutdown. The next C startup supplies an existing same-host clock anchor for B's offer endpoint. Collections with the later driver capture a third clock anchor after the fixed offer and the public archive pass. [Observed timing and exact clock reconstruction](../../../results/iteration4/sync/README.md)
