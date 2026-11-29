# Repeat the heavier validator experiment

The original signed validator uses upstream QUIC revision `9c0694bae302c062609e425436fad4cf710b7fd7`, protocol revision `98f3d051f91b5075a7014c20b77498763cb3bc94` and native evaluator `983f98599c75b209c4eacd75135cb140bd648dc7`. The measured controller and workload are frozen at `980bbe4621e3c870b9fc57ffc29e4961671ee603`. It passes a per-worker sleep setting to the existing executable. Workload generation and independent oracle replay happen before collection. Both operators use the same executable and library checksums, four-CPU affinity, one Tokio worker and one native executor in each of four validator processes. Make separate trial, audit and input directories for each operator. [Preregistered matrix](PROTOCOL.md) · [Validator build and signed evidence](../../../results/iteration2/pipeline/README.md)

The following commands assume a Linux host with four available CPUs numbered 0–3, the pinned Rust toolchain, Python 3.11 or newer and a fresh scratch directory. Use a directory on a filesystem with SQLite support. Matplotlib is required to draw the comparison. The measured source must be clean. The independently chosen 827 holdout covers four additional trials and only the repeat operator runs it.

```bash
REPO=$(pwd)
LAB=$(mktemp -d)
git worktree add --detach "$LAB/measured" 980bbe4621e3c870b9fc57ffc29e4961671ee603
cd "$LAB/measured"
cargo build --release --locked --manifest-path experiments/consensus/native-evaluator/Cargo.toml
LIB=$(realpath experiments/consensus/native-evaluator/target/release/libclob_pipeline_eval.so)
CLOB_BUILD_JOBS=2 bash experiments/iteration2/consensus/build.sh "$LAB/build" "$LIB"
BIN="$LAB/build/clob-quic-validator"
cargo build --release --locked --manifest-path experiments/consensus/vote-check/Cargo.toml
CHECK=$(realpath experiments/consensus/vote-check/target/release/clob-vote-check)
P=experiments/iteration3/heavy
for panel in primary repeat holdout; do
  python3 -B "$P/run.py" "$panel" prepare "$LAB/$panel" "$LAB/inputs"
done
```

Reserve the machine before running either operator. Each collection prints its case IDs. If any trial failed after its frozen timeout, the command exits nonzero after attempting the whole panel. Retain that directory and continue the independent operator and native diagnostics. Signed archives and reductions cover incomplete trials as well.

```bash
taskset -c 0-3 python3 -B "$P/run.py" primary run "$LAB/primary" "$LAB/inputs" --binary "$BIN" --library "$LIB"
taskset -c 0-3 python3 -B "$P/native.py" "$LIB" "$LAB/inputs" "$LAB/native-primary"
# In a distinct reserved window
taskset -c 0-3 python3 -B "$P/run.py" repeat run "$LAB/repeat" "$LAB/inputs" --binary "$BIN" --library "$LIB"
taskset -c 0-3 python3 -B "$P/run.py" holdout run "$LAB/holdout" "$LAB/inputs" --binary "$BIN" --library "$LIB"
taskset -c 0-3 python3 -B "$P/native.py" "$LIB" "$LAB/inputs" "$LAB/native-repeat"
```

After releasing both reserved windows, return to the integrated source. The signed audit checks each certificate, application block, economic state and ordered receipts. It derives the matching timing and vote chronology from four per-node archives. The independent replication also checks the measurement against a separately written reducer.

```bash
cd "$REPO"
for panel in primary repeat holdout; do
  python3 -B "$P/audit.py" "$LAB/$panel" "$LAB/inputs" "$CHECK" "$LAB/audit-$panel"
done
python3 -B "$P/reduce.py" "$LAB/figures" \
  --panel "$LAB/primary" "$LAB/audit-primary" \
  --panel "$LAB/repeat" "$LAB/audit-repeat" \
  --panel "$LAB/holdout" "$LAB/audit-holdout" \
  --native primary "$LAB/native-primary" --native repeat "$LAB/native-repeat"
```

The figure reports median and range over complete within-operator pairs. The failure table records the retained status and observed signed prefix for each censored trial. The holdout only tests two conditions and remains separate from the replicated set. The native diagnostic reports worker-side `clob_eval_block` wall and thread CPU quantiles over 128 heights per seed and size. Each measured call checks actual CLOB execution including receipt encoding and the growing consumed-ID commitments. The synthetic service delays are absent from this diagnostic.
