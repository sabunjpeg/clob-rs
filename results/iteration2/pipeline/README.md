# Four-validator execution pipeline evidence

[Design](../../../docs/iteration2-consensus-design.md) · [Protocol and decision rules](../../../experiments/iteration2/pipeline/PROTOCOL.md) · [Qualification](../consensus/qualification/README.md)

Each panel directory contains its recorded trial order in `plan.json`. Each
compressed tar file contains one trial, including its run manifest, scheduled
and actual arrival times, every captured application event, the independently
observable quorum clock, four public SQLite snapshots and the signing roster.
The snapshots preserve the consecutive-view certificate witnesses. Private
validator keys are discarded after each trial.

The [figure](analysis/pipeline.png) shows individual primary seeds as small points,
primary medians as connected circles and the independent repeat as hollow diamonds.
The latency axis uses a logarithmic scale so the two lower-load comparisons remain
visible alongside the overload measurements. [Rate table](analysis/rates.csv) ·
[Paired contrasts](analysis/pairs.csv) · [All per-trial statistics](analysis/summary.json)

## Read the measurements

Run these commands from the repository root on Linux. Python 3.11 or later
with SQLite's `deserialize` interface is required for the independent verifier;
figures use Matplotlib. Use a fresh scratch directory. The `calibration`,
`primary` and `repeat` directories remain separate.

```sh
PANEL=experiments/iteration2/pipeline
EVIDENCE=results/iteration2/pipeline
SCRATCH=$(mktemp -d)
for panel in calibration primary repeat; do
  mkdir "$SCRATCH/$panel"
  cp "$EVIDENCE/$panel/plan.json" "$SCRATCH/$panel/"
  for pack in "$EVIDENCE/$panel"/*.tar.gz; do
    tar -xzf "$pack" -C "$SCRATCH/$panel"
  done
done
python3 -B "$PANEL/summarize.py" "$SCRATCH/analysis" "$SCRATCH/primary" "$SCRATCH/repeat"
```

Regenerate inputs from the seed, height count and batch size in each manifest.
These inputs contain deterministic bytes, including the exact per-height CLOB
commands. Audit a trial with the signed-evidence checker. A successful audit
prints per-validator durable checkpoints, checked BLS aggregates, receipts and
independently computed quorum latencies. Use the same procedure on every trial.

```sh
cargo build --locked --release --manifest-path experiments/consensus/vote-check/Cargo.toml
CHECK=experiments/consensus/vote-check/target/release/clob-vote-check
python3 -B "$PANEL/workload.py" "$SCRATCH/input-701" --seed 701 --heights 48 --batch-size 32
python3 -B experiments/consensus/verify_trial.py "$SCRATCH/calibration/701-64-gated" "$SCRATCH/input-701" "$CHECK"
```

## Repeat the live runs

The coordinator used the pinned upstream QUIC client `9c0694b`, validator patch
`98f3d05`, build script `6342668`, native evaluator `983f985` and workload,
publisher and timing code `61637a8`. Each trial records the exact measured
binary, library, provenance hashes and environment. Both modes used one
Tokio worker and one native executor per validator, four loopback endpoints,
four CPUs assigned to all four processes and the publisher, and the client's
50 ms pacemaker parameter. There was no synthetic execution delay in timed runs.
Unrelated compilers and performance experiments were paused. Routine lightweight
coordinator and version-control activity continued on the shared development host.

```bash
cargo build --locked --release --manifest-path experiments/consensus/native-evaluator/Cargo.toml
LIB=$(realpath experiments/consensus/native-evaluator/target/release/libclob_pipeline_eval.so)
CLOB_BUILD_JOBS=2 bash experiments/iteration2/consensus/build.sh "$SCRATCH/build" "$LIB"
BIN="$SCRATCH/build/clob-quic-validator"
COMMON=(--inputs "$SCRATCH/new-input" --binary "$BIN" --library "$LIB"
  --protocol-revision 98f3d051f91b5075a7014c20b77498763cb3bc94
  --native-revision 983f98599c75b209c4eacd75135cb140bd648dc7)
taskset -c 0-3 python3 -B "$PANEL/matrix.py" calibration "$SCRATCH/new-cal" "${COMMON[@]}"
for panel in primary repeat; do
  python3 -B "$PANEL/matrix.py" "$panel" "$SCRATCH/new-$panel" --calibration "$SCRATCH/new-cal" "${COMMON[@]}" --prepare-only
  taskset -c 0-3 python3 -B "$PANEL/matrix.py" "$panel" "$SCRATCH/new-$panel" --calibration "$SCRATCH/new-cal" "${COMMON[@]}"
done
```

A new calibration selects three loads for the new host. Use the archived
calibration directory in the second command to repeat the originally selected
loads. The 1,000-measured-block cap changes duration at high offers. Sustainable
throughput here means passing the frozen finite-window tests for all primary
seeds. An offline certificate audit establishes what was durably committed.
Latencies come from trusted local monotonic telemetry and the local observer.
