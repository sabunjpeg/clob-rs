# Restore and recheck the attribution study

Run the commands below from the integrated checkout. Python 3.11 or later, a current Python tarfile implementation supporting the data extraction filter and the `zstd` executable are required. The output is a fresh directory with the four trial panels, generated inputs, separate sampler streams and independent signed reports. Its plan and archive identities must match all 30 declared trials. Each profile receives a per-file summary of validated sample intervals, CPU time and any incomplete final bytes. A partial final line stays in the public raw sidecar and is excluded from the interval counts.

```bash
study=results/iteration4/attribution
driver=experiments/iteration4/attribution
scratch=$(mktemp -d)
python3 -B "$driver/evidence.py" restore "$study" "$scratch/restored"
python3 -B "$driver/reduce.py" --raw "$scratch/restored" --audits "$scratch/restored/audits" \
  --independent-metrics "$study/independent/metrics.json" --out "$scratch/analysis" --no-figures
for name in trials.csv contrasts.csv capacity.csv capacity-heights.csv provisional-dispatch.csv stock-replication.csv repeat-crosscheck.csv summary.md; do
  cmp "$study/analysis/$name" "$scratch/analysis/$name"
done
python3 -B "$driver/height_delays.py" "$scratch/restored/primary" "$scratch/height" --no-figure
cmp "$study/analysis/height-delays.csv" "$scratch/height/height-delays.csv"
for key in 911-C100-d50 911-C300-d50; do
  python3 -B experiments/iteration4/profile/summarize.py "$scratch/restored/profiles/$key" \
    --report "$scratch/restored/profile/$key/run.json" --window offered > "$scratch/$key.json"
  cmp "$study/profiles/$key.json" "$scratch/$key.json"
done
```

Both independent history verifiers use the actual signed block and application evidence. Build the locked B and C verifier executables and use a Python environment containing the pinned cryptographic decoders. The output contains one signed replay report per declared trial, keyed by panel and trial. The CI workflow checks all 30 decoded report objects and separately reproduces the unseen seed’s eight metrics records. [CI commands](../../../.github/workflows/attribution-evidence.yml)

```bash
python3 -m venv "$scratch/decoder"
source "$scratch/decoder/bin/activate"
pip install blake3==1.0.8 eth-account==0.13.7 coincurve==21.0.0
cargo build --locked --release --manifest-path experiments/consensus/vote-check/Cargo.toml
cargo build --locked --release --manifest-path experiments/iteration3/c-audit/bls/Cargo.toml
b=experiments/consensus/vote-check/target/release/clob-vote-check
c=experiments/iteration3/c-audit/bls/target/release/clob-monad-signatures
python -B "$driver/audit.py" "$scratch/restored" "$scratch/restored/inputs" "$scratch/rechecked" "$b" "$c"
python -B experiments/iteration4/independent/panel.py "$scratch/restored" "$b" "$c" "$scratch/independent" --panel repeat
```

The original collector stages the four plans and exact fixture identities, independently calculated signed reports and all node sampler files. Public trial archives reuse the previous comparison’s whitelist and deterministic compressor. Each restored archive must match its recorded SHA-256, byte length and member count. Plans and signed reports have separate recorded hashes. The results directory may already contain analysis or other evidence. Packing requires fresh `raw` and `audits` subdirectories.

```bash
python -B "$driver/audit.py" /tmp/dsr4-attribution /tmp/dsr4-inputs /tmp/dsr4-audits "$b" "$c"
python -B "$driver/evidence.py" pack /tmp/dsr4-attribution /tmp/dsr4-inputs \
  /tmp/dsr4-profiles /tmp/dsr4-audits "$study"
```

## Retained collection

The public corpus contains 30 trial bundles, four fixture bundles and two sampler bundles. Together they hold 38,585 files in 33,934,766 compressed bytes. All eight validator sampler streams end on complete records. The raw C300 and C100 runs contain 832 and 516 complete intervals respectively across their four validators. Only whole intervals inside the publisher’s offer window contribute to the separate offered-window profile summaries. [Archive identities](../../../results/iteration4/attribution/raw/inventory.json)

The primary 911 C200/50 node 2 journal ends with the first 49 bytes of frame 1,906. The archived snapshot retains those bytes. The signed-history verifier records the suffix offset, hash and last complete frame digest. It used the preceding 1,905 complete frames for that validator and verified the entire 68-height application workload, 73 quorum certificates and 288 vote signatures for this trial. [Signed report](../../../results/iteration4/attribution/audits/primary/911-C200-d50.json)
