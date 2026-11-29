# Independent execution and signed replay of the sensitivity panel

The independent operator regenerated every input on the four-CPU cloud host, launched 30 fresh four-validator trials in a new randomized order and ran a prespecified extra seed for the largest real batch and longest injected wait. All 34 independent trials reached verified finality. The primary reached its measurement window in 29 of 30 trials. Each window covered 128 nonempty blocks at 49.5 offered blocks per second after a 16-height prelude. [Frozen protocol](../../../experiments/iteration3/heavy/PROTOCOL.md) · [Repeat plan](repeat/plan.json) · [Extra seed plan](holdout/plan.json)

For the 1,024-command batch, all three repeated seed pairs favored asynchronous voting on both verified p95 latency and verified throughput. Median gated/asynchronous verified p95 was **2.78×** (range 1.99–3.02), and median asynchronous/gated verified throughput was **1.25×**. The additional seed 827 yielded 2.70× and 1.22× respectively. The 32-command, no-sleep control had a repeated median throughput ratio of 1.00×. The 32-command, 30 ms sleeping-worker condition recorded an early dispatch on all 1,536 measured asynchronous vote events in the repeat. That condition adds sleep before each native job. It measures a different intervention from the genuine 1,024-command batch. [Paired outcomes](../heavy/analysis/pairs.csv) · [Per-node chronology](../heavy/analysis/nodes.csv)

Independently reconstructed all eleven input sequences and checked 718,848 commands and 359,424 fills. Every native state and ordered receipt root matched the independent model at every block, including twelve empty drain blocks per input. The isolated native diagnostic recorded 1,296 per-block samples. Four-process trials used release driver `980bbe4621e3c870b9fc57ffc29e4961671ee603`. The verification scripts used the independently reconstructed chain and actual four-node signed checkpoints. [Per-input root checks](input-checks.json) · [Component observations](native/observations.jsonl.gz) · [Component manifest](native/manifest.json)

Across all three panels, the independent checker verified 9,339 distinct BLS aggregate records **summed over trials**, each under that trial's fresh public roster. The only incomplete trial (primary, seed 809, 32 commands, 30 ms sleep, asynchronous) released the 16 prelude bodies and never crossed the measurement boundary. Its four durable commit cursors were 3, 2, 2 and 3. Five signed aggregates were present and no node verified a nonempty application height. This run has no latency or throughput value. The other 63 runs reached all four final confirmations. [Primary audit](audit/primary.json.gz) · [Repeat audit and worker chronology](audit/repeat.json.gz) · [Holdout audit and worker chronology](audit/holdout.json.gz)

## Reproduce

Use the binary and shared-library paths and SHA-256 identities identified in each raw trial manifest. Each panel retains one compressed archive per key, with four public histories, roster, timing and readiness events, scheduled and actual arrivals and quorum observations. The full standard signed-verification JSON for every completed independent trial is also available as a compressed mapping from key to report. [Repeat signed replay reports](audit/repeat-witnesses.json.gz) · [Holdout signed replay reports](audit/holdout-witnesses.json.gz)

```bash
# From the integrated checkout, reconstruct 11 inputs and compare native roots.
SCRATCH=$(mktemp -d)
python3 -B experiments/iteration3/review/native.py "$NATIVE_LIBRARY" "$SCRATCH/inputs" "$SCRATCH/input-checks.json"
git worktree add --detach "$SCRATCH/driver" 980bbe4621e3c870b9fc57ffc29e4961671ee603
for panel in repeat holdout; do
  python3 -B "$SCRATCH/driver/experiments/iteration3/heavy/run.py" "$panel" prepare "$SCRATCH/$panel" "$SCRATCH/inputs"
  # Reserve the host before each subsequent run.
  taskset -c 0-3 python3 -B "$SCRATCH/driver/experiments/iteration3/heavy/run.py" "$panel" run "$SCRATCH/$panel" "$SCRATCH/inputs" --binary "$B_VALIDATOR" --library "$NATIVE_LIBRARY"
  python3 -B experiments/iteration3/review/audit.py "$panel" "$SCRATCH/$panel" "$SCRATCH/inputs" "$BLS_VERIFIER" "$SCRATCH/audit-$panel.json" --witnesses "$SCRATCH/witness-$panel"
done
taskset -c 0-3 python3 -B "$SCRATCH/driver/experiments/iteration3/heavy/native.py" "$NATIVE_LIBRARY" "$SCRATCH/inputs" "$SCRATCH/component"
```

For an offline audit of the published trial archives, copy the matching `plan.json` and extract the trial archives into a fresh panel directory. Use the same `audit.py` command on that directory. Measured confidence is limited by the same-host design, three primary seeds, finite offered window and the one censored arm.
