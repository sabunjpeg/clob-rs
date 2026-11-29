# Vote pacing at an offered 4.92 blocks/s

Each 4.92 blocks/s trial used four validators on one cloud host, eight prelude blocks, 60 measured blocks, 32 commands and 16 fills per nonempty block. The 4.92 blocks/s offer releases one block every 203.25 ms. B-stock and C-stock use their original release binaries. The C parameter controls share an experimental release binary. Each unprofiled condition at this offer has two primary seeds and one independent seed.

## Verification latency and backlog

The primary columns give the median of each trial-level measure across seeds 911 and 929. The independent columns give seed 1451. Verified p95 measures elapsed time from scheduled release to the third validator’s local verification of the fill commitment anchored three heights later. Tail service counts verified nonempty blocks in the last three quarters of the fixed offer window. The backlog is the time-weighted number of scheduled, unverified blocks. Δ is Q4 minus Q1.

| Condition | Primary p95 (ms) | Tail blocks/s | Δ backlog | Pass | Independent p95 (ms) | Tail blocks/s | Δ backlog | Pass |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B-stock | 1,037 | 5.47 | -0.208 | 2/2 | 1,037 | 5.47 | -0.224 | 1/1 |
| C-stock | 7,366 | 3.28 | 14.8 | 0/2 | 7,370 | 3.28 | 14.8 | 0/1 |
| C100-d50 | 849 | 5.03 | -0.129 | 2/2 | 844 | 5.03 | -0.103 | 1/1 |
| C100-d100 | 840 | 5.03 | -0.127 | 2/2 | 839 | 5.03 | -0.143 | 1/1 |
| C200-d50 | 1,210 | 4.92 | -0.0209 | 2/2 | 1,202 | 4.92 | -0.028 | 1/1 |
| C300-d50 | 7,370 | 3.28 | 14.8 | 0/2 | 7,352 | 3.28 | 14.8 | 0/1 |
| C300-d100 | 7,270 | 3.28 | 14.8 | 0/2 | 7,335 | 3.28 | 14.8 | 0/1 |
| C400-d50 | 13,625 | 2.51 | 22.4 | 0/2 | 13,582 | 2.51 | 22.3 | 0/1 |

A finite-window pass requires at least 99% timely release to all four replicas within one second, tail verification rate at least 95% of the offer, and backlog growth no greater than max(3 blocks, 2% of the cohort). The tail includes any prelude heights served within the window.

## Same-seed changes

Differences subtract the reference from the candidate. The ratio divides the candidate by the reference. C’s base round timeout is vote pace plus four times delta. The 100/100 and 300/50 pair holds that timeout at 500 ms while changing the vote pace and delta. The separate delta controls preserve the stated vote pace. The controls can also change acceptable block timestamps.

| Candidate / reference | Δ p95 ms, 911 | Δ p95 ms, 929 | Δ p95 ms, 1451 | p95 ratio, 911 | p95 ratio, 929 | p95 ratio, 1451 |
| --- | --- | --- | --- | --- | --- | --- |
| C-stock / B-stock | 6,332 | 6,326 | 6,333 | 7.1 | 7.1 | 7.1 |
| C300-d50 / C-stock | 7.46 | -0.828 | -18.2 | 1 | 1 | 0.998 |
| C100-d50 / C300-d50 | -6,520 | -6,522 | -6,508 | 0.116 | 0.114 | 0.115 |
| C200-d50 / C300-d50 | -6,148 | -6,171 | -6,150 | 0.166 | 0.162 | 0.163 |
| C400-d50 / C300-d50 | 6,206 | 6,305 | 6,230 | 1.84 | 1.86 | 1.85 |
| C100-d100 / C300-d50 | -6,536 | -6,524 | -6,513 | 0.114 | 0.114 | 0.114 |
| C100-d100 / C100-d50 | -16.1 | -1.87 | -4.28 | 0.981 | 0.998 | 0.995 |
| C300-d100 / C300-d50 | -2.27 | -198 | -16.9 | 1 | 0.973 | 0.998 |

## Separate 24 blocks/s service probes

Seed 1499 supplied each C pace setting with delta fixed at 50 ms. Measured service is 28 height increments divided by elapsed time from third-replica verified H12 to third-replica verified H40. The minimum available backlog counts blocks delivered to all four validators minus the verified height, sampled at every local third-verification event from H12 through H40. It includes work waiting for delayed finality. Each setting has one capacity probe.

| Condition | Pace (ms) | H12–H40 time (s) | Verified blocks/s | Mean interval (ms) | Interval minus pace (ms) | Min. available backlog | H12 backlog | H40 backlog |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C100-d50 | 100 | 2.88 | 9.71 | 103 | 3 | 8 | 18 | 8 |
| C200-d50 | 200 | 5.67 | 4.94 | 202 | 2.49 | 8 | 36 | 8 |
| C300-d50 | 300 | 8.48 | 3.3 | 303 | 2.84 | 8 | 36 | 8 |
| C400-d50 | 400 | 11.3 | 2.48 | 403 | 2.78 | 8 | 36 | 8 |

Across the four sampled settings, a descriptive linear fit gave 99.97 ms of additional mean verified interval for each additional 100 ms of configured pace. The intercept was 2.85 ms and the largest absolute residual was 0.30 ms. The capacity panel has one workload seed and one run per setting.

## Original stock workload reproduction

Seeds 911 and 929 share the original study’s exact input manifest, oracle, stock validator executables and native library. Ratios divide fresh p95 latency by the historical p95 on that seed and arm.

| Arm | Seed | Earlier p95 (ms) | Fresh p95 (ms) | Fresh / earlier | Earlier pass | Fresh pass |
| --- | --- | --- | --- | --- | --- | --- |
| B | 911 | 1,041 | 1,037 | 0.996 | True | True |
| C | 911 | 7,364 | 7,369 | 1 | False | False |
| B | 929 | 1,038 | 1,038 | 1 | True | True |
| C | 929 | 7,172 | 7,364 | 1.03 | False | False |

## Profiled runs

The two instrumented runs used seed 911. Whole-child CPU includes key generation, startup, active execution and shutdown. Wall-clock latency includes waiting. The separate profiler files decompose the measured boundaries.

| Profile condition | Status | Verified p95 (ms) | Tail blocks/s | Child user CPU (s) | Child system CPU (s) |
| --- | --- | --- | --- | --- | --- |
| C300-d50 | complete | 6,851 | 3.28 | 2.77 | 2.06 |
| C100-d50 | complete | 839 | 5.03 | 2.43 | 1.48 |

## Timing by stage

Each column uses the trial’s own 95th-percentile height for that stage. The first local vote dispatch is filtered to the eventual canonical block. The other columns use the third local replica. Differences between these marginal quantiles need not describe a single height’s timeline. The independent timing reconstruction follows the same verified-p95 height through all stages.

| Condition | Panel | First canonical dispatch p95 (ms) | Third executed p95 (ms) | Third ordered p95 (ms) | Third verified p95 (ms) |
| --- | --- | --- | --- | --- | --- |
| B-stock | primary | 17.4 | 15.5 | 428 | 1,037 |
| B-stock | repeat | 16.5 | 15.3 | 428 | 1,037 |
| C-stock | primary | 5,864 | 5,861 | 6,458 | 7,366 |
| C-stock | repeat | 6,136 | 5,866 | 6,466 | 7,370 |
| C300-d50 | primary | 5,943 | 5,864 | 6,464 | 7,370 |
| C300-d50 | repeat | 6,125 | 5,840 | 6,442 | 7,352 |
| C100-d50 | primary | 26.3 | 17.6 | 240 | 849 |
| C100-d50 | repeat | 17.7 | 14.3 | 236 | 844 |
| C100-d100 | primary | 14.2 | 13.4 | 231 | 840 |
| C100-d100 | repeat | 16 | 12.8 | 230 | 839 |

## Coverage

30 of 30 planned trials completed. The CSVs retain every planned trial and paired contrast. 30 completed trials were cross-checked against independent signed-proof reports, covering 720 local and controller timing, service and finite-window fields.

The matched comparisons cover this host, workload and four-validator deployment. The direct timing records and signed-stage reconstruction are needed to distinguish where time accumulated.

![Individual seed latency, backlog and plateau probe observations](pacing-results.png)

[Same-seed contrasts](contrasts.csv) · [Trial-level data](trials.csv) · [H12–H40 per-height clocks](capacity-heights.csv)

The separate event-level reduction of the eight repeat trials matched 280 timing and provenance fields.

## Reproduction

With the raw archives restored under `$RAW`, run from the repository root.

```sh
python3 -B experiments/iteration4/attribution/reduce.py \
  --raw "$RAW" --audits results/iteration4/attribution/audits \
  --independent-metrics results/iteration4/attribution/independent/metrics.json \
  --out "$OUTPUT"
```

Matplotlib 3.7 or later renders the figure. Adding `--no-figures` regenerates the same CSVs and Markdown using only the Python standard library.
