# Matched four-validator HotStuff-family and MonadBFT measurements

Both optimized four-validator implementations completed every registered case. The archive contains two calibration arms, 20 primary arms, eight independent arms, four separate diagnostics and 16 exact input fixtures, including the shared qualification fixture. The independent BLS checks authenticate 873 distinct HotStuff-family aggregate signatures and 862 Monad quorum certificates summed across the 17 fresh rosters in each arm. Separate C checks authenticate vote, timeout and round signatures, per-validator hash-chained journals of authenticated messages and pre-send signing fences and the ordering evidence available at each finalized marker. [Findings](../../../docs/iteration3-findings.md) · [Tables and figures](analysis/summary.md) · [Signed-data checks](audits) · [Archive inventory](raw/inventory.json)

## Reproduce the recorded measurements

The source and exact build receipt identify a pinned HotStuff-family binary, optimized Monad consensus host and one native CLOB shared library. The nine paired primary load comparisons use the identical body bytes, release scheduler, expected economic outcomes and three-height delayed commitment. Each run starts with a new roster, four databases and four process endpoints. A single AMD EPYC 9V74 Linux host provided four CPU equivalents and 16 GiB, with all validators and the controller constrained to cores 0–3. The 50 ms pacemaker parameter is applied to the respective implementations' own timing logic. Qualification, targeted-leader and bandwidth diagnostics use 150 ms. An ordinary outage leaves validator 3 down for about one second. [Preregistered methodology](../../../experiments/iteration3/comparison/PROTOCOL.md) · [HotStuff build](../../../experiments/iteration2/consensus/build.sh) · [MonadBFT build and deployment](../../../experiments/iteration3/monad-consensus/README.md) · [Native and release fingerprints](../monad-consensus/release/build.json)

The commands below restore the original archives and recalculate the tables and figures from the repository root. Use Python 3.12+, Python with matplotlib for figures, zstd and an empty output directory. Paths under the output root correspond directly to keys in the three original plans. The independent verifier instructions cover the C cryptographic prerequisites. [C evidence verification](../../../docs/iteration3-c-design-review.md)

```sh
driver=experiments/iteration3/comparison
result=results/iteration3/comparison
scratch=$(mktemp -d)
python3 -B "$driver/restore.py" "$result/raw" "$scratch"
python3 -B "$driver/reduce.py" --calibration "$scratch/calibration" --primary "$scratch/primary" \
  --repeat "$scratch/repeat" --diagnostic "$scratch/diagnostics/leader-B" --diagnostic "$scratch/diagnostics/leader-C" \
  --diagnostic "$scratch/diagnostics/bandwidth-B" --diagnostic "$scratch/diagnostics/bandwidth-C" \
  --independent-metrics "$result/independent-repeat/metrics.json" --output "$scratch/analysis"
```

Rebuild the B signature verifier and follow the C verifier's dependency instructions. With `C_CHECKER` set to the absolute path to its compiled blst checker, the following commands authenticate the four full local histories for every recorded arm.

```sh
cargo build --locked --release --manifest-path experiments/consensus/vote-check/Cargo.toml
b_checker=experiments/consensus/vote-check/target/release/clob-vote-check
for panel in calibration primary repeat diagnostics; do
  b_inputs="$scratch/inputs"
  if test "$panel" = diagnostics; then b_inputs="$b_inputs/inputs"; fi
  python3 -B "$driver/verify_b.py" "$panel" "$scratch/$panel" "$b_inputs" "$b_checker" "$scratch/proofs/$panel"
  python3 -B experiments/iteration3/c-audit/panel.py "$scratch/$panel" "$scratch/inputs" "$scratch/proofs/$panel" "$C_CHECKER"
done
```

For fresh experiments, reserve the host during timing. Set `HOTSTUFF`, `MONAD` and `NATIVE_LIB` to the absolute paths to the release binaries and library in the build receipts. Repeat the 18-height missing/wrong-body and crash-recovery qualifier with two fresh rosters and audit both before timing. Run calibration first, then primary and repeat. The two seeded load orders and all prerequisites are in the frozen protocol. Use a different empty output root for each new collection.

```bash
driver=experiments/iteration3/comparison
out=$(mktemp -d)
common=(--hotstuff "$HOTSTUFF" --monad "$MONAD" --library "$NATIVE_LIB"
        --c-revision f59d69a515b368265ddd6948495d2fea7fc72a0d --inputs "$out/inputs")
for panel in calibration primary repeat; do
  selected=()
  if [[ $panel != calibration ]]; then selected=(--calibration "$out/calibration"); fi
  python3 -B "$driver/panel.py" "$panel" "$out/$panel" "${common[@]}" "${selected[@]}" --prepare-only
  taskset -c 0-3 python3 -B "$driver/panel.py" "$panel" "$out/$panel" "${common[@]}" "${selected[@]}"
done
```

## Verification boundaries

Each audited workload result includes the signed order of the containing block, the correct filled receipts and economic state, and a finalized H+3 block carrying its commitments. A provisional dispatch in the table measures one validator voting for the eventual canonical block. C may send one standalone vote envelope to multiple destinations. The vote-dispatch metric counts those sends. Some C timeout messages also carry a signed vote share, which the finality proof counts under its signing domain. The raw records distinguish vote sends, distinct signatures and finality. Process-side timestamps share the host's monotonic clock. Signatures authenticate contents, while those clocks measure latency. The local publisher supplied identical bytes independently at each validator.

The C audit reconstructs quorum evidence from received certificates, standalone votes and authentic vote shares carried by upstream timeout messages. On the 3.28 blocks/s independent C run, shutdown interrupted writing an extra prospective H53 body to the local ledger. The complete signed body was recovered from the same validator's durable input journal. All four local finalized prefixes through H51 already included the H+3 carrier for the final workload height H48. In the bandwidth diagnostic two final telemetry lines were interrupted at shutdown. The journal and signed evidence still cover all measured results. [Per-trial verification](audits/repeat) · [Diagnostic verification](audits/diagnostics)
