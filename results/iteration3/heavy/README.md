# Native execution load and asynchronous voting

With 1,024 genuine exchange commands per block, asynchronous voting reduced scheduled-to-verified p95 latency by **2.29×** in the primary panel and **2.78×** in the independent repeat. At the same offered load, verified command throughput increased by **1.21×** and **1.25×**. All six 1,024-command pairs and a separate held-out seed favored the asynchronous mode on both measures. At 32 commands, median verified throughput was effectively equal. These observations concern four local validators running one fixed-body, delayed-commitment application. [Preregistered protocol](../../../experiments/iteration3/heavy/PROTOCOL.md) · [Complete seed-level comparisons](analysis/pairs.csv)

## Real workload and worker delay

The numerator for the latency ratio is gated p95 divided by asynchronous p95. The throughput ratio is asynchronous divided by gated. Values are medians of the within-seed ratios. Each collection has three paired seeds except the primary 30 ms row, where two pairs reached the measured window. The publisher offered 49.5 blocks/s in every case. In the first three rows, larger batches contain more real matching, settlement, ID-set commitment, encoding and body-validation work.

| Commands/block | Injected worker sleep | Verified p95 ratio, primary / repeat | Verified commands/s ratio, primary / repeat |
| ---: | ---: | ---: | ---: |
| 32 | 0 ms | 1.02 / 1.09 | 1.00 / 1.00 |
| 256 | 0 ms | 2.07 / 1.80 | 1.06 / 1.07 |
| 1,024 | 0 ms | 2.29 / 2.78 | 1.21 / 1.25 |
| 32 | 12 ms | 17.44 / 23.07 | 2.13 / 2.13 |
| 32 | 30 ms | 5.45 / 5.55 | 2.67 / 2.67 |

![Paired finality and throughput effects for larger real batches and sleeping workers](analysis/sensitivity.svg)

Points are medians and horizontal bars span the complete seed range. For 256-command real batches the primary latency ratios ranged from 0.67 to 2.29, and the repeat ranged from 0.98 to 1.96. For 1,024-command batches the ranges were 2.20–3.01 and 1.99–3.02. The independent 827 holdout yielded 2.70× lower p95 and 1.22× higher verified throughput for 1,024 commands, and a 5.50× p95 ratio for 32 commands with a 30 ms sleep. The figure and table exclude the held-out seed. [Trial-level latencies, rates and backlog](analysis/trials.csv)

**Work and chronology.** Direct native evaluation consumed median thread CPU of 0.080, 0.661 and 2.642 ms per block in the primary at 32, 256 and 1,024 commands. The repeat measured 0.079, 0.620 and 2.694 ms. These are medians of the three per-seed median block times after warm-up. The separate, single-thread ABI diagnostic runs actual matching and commitment computation. At 1,024 commands the median share of asynchronous votes dispatched before **local execution of the same height** was 21.1% in the primary and 18.4% in the repeat. All gated votes followed local execution. The experiments establish overlap on this workload. Variation in submission handling, admission and consensus work also contributes to the overall timing differences. [Native CPU and wall quantiles](analysis/native.csv) · [Per-validator chronology](analysis/nodes.csv)

**Backlog.** The largest real batches offered 50,688 commands/s. Median primary verified rates were 35,904 commands/s gated and 43,296 asynchronous. The respective median first-to-last-quarter pending counts increased from 8.13 to 32.72 blocks and from 6.85 to 19.26 blocks. Faster confirmation still left growing work at the end of these short windows. The 12 and 30 ms treatments deliberately put the existing worker thread to sleep before each real native call. The resulting gains describe sensitivity to worker availability. [Primary raw measurements](primary) · [Trial-level results](analysis/trials.csv)

![Direct native thread CPU and scheduled backlog across the three real batch sizes](analysis/native-backlog.svg)

Points show medians over three trace seeds. On the left each seed contributes its median block CPU time. On the right each seed contributes its time-average scheduled-to-verified backlog during the final quarter of the offer.

**Retained failure.** The primary asynchronous 809/32/30 trial timed out before verifying its warm-up target. All 16 warm-up bodies had been released. The audit verified five distinct signed quorum certificates and durable commit heights 3, 2, 2 and 3. No validator reported a verified nonempty result and the measured publisher window never began. The logs contain stale-view and duplicate-vote rejections. The evidence does not establish the cause of the stall. All 30 exact independent repeat trials and the four separate held-out trials completed, including the corresponding 809 condition. Ratios for the primary 30 ms row are conditional on the two completed pairs. [Failed public archive](primary/809-32-30-overlap.tar.gz) · [Signed prefix audit](primary/audits/809-32-30-overlap.json) · [Failure table](analysis/failures.csv)

## Reproduction and limits

All real trials used four optimized QUIC validator processes on the same four logical CPUs, a real sequential CLOB inside each validator, 16 warm-up heights and 128 measured heights over a 2.586-second offered window. A result counted as verified after three distinct validators observed both its native execution and the signed ordered anchor at h+3. The offline verifier reconstructed every command, ordered receipt, state commitment and actual consecutive-view certificate witness. The independent operator audited all 64 declared trials, including the original partial prefix. Time quantiles rely on local monotonic clocks. Startup, drained finality, short-window throughput, readiness failures and per-node vote chronology remain separately observable. The two collections reuse the same cloud machine, optimized binary and library. They do not establish sustainable or wide-area performance. [Input hashes and trial order](primary/plan.json) · [Primary signed audits](primary/audits) · [Independent evidence](../heavy-independent) · [Commands for rebuilding, collection and figures](../../../experiments/iteration3/heavy/README.md)

To rebuild from the committed archives, extract each trial into the directory containing its panel's plan. The public archives hold only rosters, certificate histories, events, arrivals, run settings and failure logs. The reducer reads the committed independent witness archives and compressed native observations directly. Comparing its output with the tracked analysis directory checks both the tables and figures.

```bash
P=experiments/iteration3/heavy
D=results/iteration3/heavy
I=results/iteration3/heavy-independent
SCRATCH=$(mktemp -d)
for panel in primary repeat holdout; do
  origin="$I/$panel"
  if test "$panel" = primary; then origin="$D/primary"; fi
  mkdir "$SCRATCH/$panel"
  cp "$origin/plan.json" "$SCRATCH/$panel/"
  for archive in "$origin"/*.tar.gz; do tar -xzf "$archive" -C "$SCRATCH/$panel"; done
done
python3 -B "$P/reduce.py" "$SCRATCH/figures" \
  --panel "$SCRATCH/primary" "$D/primary/audits" \
  --panel "$SCRATCH/repeat" "$I/audit/repeat-witnesses.json.gz" \
  --panel "$SCRATCH/holdout" "$I/audit/holdout-witnesses.json.gz" \
  --native primary "$D/primary/native" --native repeat "$I/native"
diff -rq "$D/analysis" "$SCRATCH/figures"
```
