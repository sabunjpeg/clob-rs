# Four-validator implementation comparison

B runs the asynchronous HotStuff-family validator over QUIC. C runs the MonadBFT validator over signed UDP. Each arm has four local validators, the same native matching implementation and matched workloads. The comparison includes the complete protocol, transport, persistence and host implementation in each arm.

## Calibration

Each arm received 64 blocks/s. Service over H16–H40 determines the three offers. Pending values are time-weighted means of scheduled but unverified blocks in the first and last offer quarters.

| Arm | H16–H40 blocks/s | Q1 pending | Q4 pending | Drain after last offer (ms) |
| --- | --- | --- | --- | --- |
| C | 3.28 | 10.5 | 39.2 | 13,041 |
| B | 54.8 | 7.29 | 13.5 | 248 |

## Intact load panel

Each cell gives a median across the primary workload seeds or the single independent seed. The throughput window covers the final three quarters of the offer period and counts nonempty heights, including outstanding prelude work. Zero means no three-validator verification landed in that window. Latency includes queueing from scheduled body release to the third distinct validator and can extend into the drain.

| Panel | Blocks/s offered | Arm | Complete / planned | Finite passes / planned | Verified fills/s | Ordered p95 (ms) | Executed p95 (ms) | Verified p95 (ms) | Pending Δ | Votes before execution / all |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| primary | 1.97 | B | 3/3 | 0/3 | 49 | 11,198 | 20.9 | 11,198 | 13.7 | 0/588 |
| primary | 1.97 | C | 3/3 | 3/3 | 33.3 | 1,040 | 81.5 | 2,563 | -0.0436 | 1/490 |
| primary | 3.28 | B | 3/3 | 3/3 | 61.2 | 939 | 22.8 | 1,854 | -0.297 | 1/728 |
| primary | 3.28 | C | 3/3 | 3/3 | 52.5 | 885 | 288 | 1,795 | -0.139 | 0/787 |
| primary | 4.92 | B | 3/3 | 3/3 | 87.5 | 432 | 19.9 | 1,041 | -0.223 | 0/720 |
| primary | 4.92 | C | 3/3 | 0/3 | 52.5 | 6,384 | 5,856 | 7,172 | 14.8 | 0/1199 |
| repeat | 1.97 | B | 1/1 | 0/1 | 49 | 11,199 | 17.5 | 11,199 | 13.7 | 1/196 |
| repeat | 1.97 | C | 1/1 | 1/1 | 33.3 | 678 | 80.7 | 2,065 | -0.495 | 0/164 |
| repeat | 3.28 | B | 1/1 | 1/1 | 61.2 | 936 | 20.9 | 1,851 | -0.286 | 0/236 |
| repeat | 3.28 | C | 1/1 | 1/1 | 52.5 | 889 | 291 | 1,801 | -0.203 | 0/262 |
| repeat | 4.92 | B | 1/1 | 1/1 | 87.5 | 434 | 19.9 | 1,043 | -0.216 | 0/240 |
| repeat | 4.92 | C | 1/1 | 0/1 | 52.5 | 6,193 | 5,595 | 7,105 | 14.9 | 0/399 |

Arm B passed on all three primary seeds and the independent seed at 3.28, 4.92 blocks/s.
Arm C passed on all three primary seeds and the independent seed at 1.97, 3.28 blocks/s.

A finite pass requires at least 99% of offered bodies delivered to all four nodes within one second of schedule, final-three-quarter verified service at least 95% of offered rate, and Q4 minus Q1 mean pending no greater than max(3 blocks, 2% of cohort). Each trial tests a bounded window on one host.

## Matched seeds

Ratios divide C by B within the same seed and offer. A ratio above one denotes higher C throughput or longer C latency, depending on the column. The raw arm values are retained when a zero denominator makes a quotient undefined.

| Panel | Seed | Blocks/s | B fills/s | C fills/s | C/B fills/s | C/B verified p95 | B / C finite test | B / C status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| primary | 911 | 1.97 | 49 | 33.3 | 0.679 | 0.229 | fail / pass | complete / complete |
| primary | 911 | 3.28 | 61.2 | 52.5 | 0.857 | 0.967 | pass / pass | complete / complete |
| primary | 911 | 4.92 | 87.5 | 52.5 | 0.6 | 7.07 | pass / fail | complete / complete |
| primary | 919 | 1.97 | 49 | 33.3 | 0.679 | 0.184 | fail / pass | complete / complete |
| primary | 919 | 3.28 | 61.2 | 52.5 | 0.857 | 0.833 | pass / pass | complete / complete |
| primary | 919 | 4.92 | 87.5 | 52.5 | 0.6 | 6.53 | pass / fail | complete / complete |
| primary | 929 | 1.97 | 49 | 33.3 | 0.679 | 0.229 | fail / pass | complete / complete |
| primary | 929 | 3.28 | 61.2 | 52.5 | 0.857 | 0.97 | pass / pass | complete / complete |
| primary | 929 | 4.92 | 87.5 | 52.5 | 0.6 | 6.91 | pass / fail | complete / complete |
| repeat | 937 | 1.97 | 49 | 33.3 | 0.679 | 0.184 | fail / pass | complete / complete |
| repeat | 937 | 3.28 | 61.2 | 52.5 | 0.857 | 0.973 | pass / pass | complete / complete |
| repeat | 937 | 4.92 | 87.5 | 52.5 | 0.6 | 6.81 | pass / fail | complete / complete |

Finite-window throughput counts the prelude heights that verify during the tail. The trial CSV reports measured and prelude contributions separately. Bursts of work carried into the tail can raise measured throughput above the offer even when the backlog criterion fails.


## Descriptive pre-finality signal

For each measured height we took the first local vote dispatch for the eventual canonical block across the four nodes. B uses the finalized application ID. C also requires the upstream block ID in the durable height marker. A single local dispatch provides an early timing signal. Quorum ordering and verified fills are measured separately. This post hoc measure conditions on the branch that eventually finalized.

| Panel | Offered blocks/s | Arm | Covered / offered heights | First vote p50 (ms) | First vote p95 (ms) | Third ordered p95 (ms) | Third verified p95 (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| primary | 1.97 | B | 72/72 | 10 | 20.7 | 11,198 | 11,198 |
| primary | 1.97 | C | 72/72 | 12 | 366 | 1,040 | 2,563 |
| primary | 3.28 | B | 120/120 | 12.8 | 24.5 | 939 | 1,854 |
| primary | 3.28 | C | 120/120 | 270 | 568 | 885 | 1,795 |
| primary | 4.92 | B | 180/180 | 13.6 | 19.8 | 432 | 1,041 |
| primary | 4.92 | C | 180/180 | 3,180 | 5,874 | 6,384 | 7,172 |
| repeat | 1.97 | B | 24/24 | 9.83 | 15.4 | 11,199 | 11,199 |
| repeat | 1.97 | C | 24/24 | 11.9 | 364 | 678 | 2,065 |
| repeat | 3.28 | B | 40/40 | 13 | 17.1 | 936 | 1,851 |
| repeat | 3.28 | C | 40/40 | 533 | 568 | 889 | 1,801 |
| repeat | 4.92 | B | 60/60 | 14.6 | 23 | 434 | 1,043 |
| repeat | 4.92 | C | 60/60 | 3,470 | 5,801 | 6,193 | 7,105 |

At 1.97 blocks/s, the primary median p95 for first canonical dispatch was 20.7 ms in B and 366 ms in C. The corresponding p95s for third-replica ordering were 11,198 and 1,040 ms. Third-replica verification reached 11,198 and 2,563 ms.

At 4.92 blocks/s, the primary median p95 for first canonical dispatch was 19.8 ms in B and 5,874 ms in C. The corresponding p95s for third-replica ordering were 432 and 6,384 ms. Third-replica verification reached 1,041 and 7,172 ms.

## Replication by offered load

Each primary value is the median of the three within-seed C/B ratios with their full range. The independent ratio uses a fresh fourth seed. Undefined ratios retain the reason in the seed table.

| Offered blocks/s | Measure | Primary C/B median [min, max] | Independent C/B |
| --- | --- | --- | --- |
| 1.97 | Verified fills/s | 0.679 [0.679, 0.679], n=3 | 0.679 |
| 1.97 | Verified p95 latency | 0.229 [0.184, 0.229], n=3 | 0.184 |
| 3.28 | Verified fills/s | 0.857 [0.857, 0.857], n=3 | 0.857 |
| 3.28 | Verified p95 latency | 0.967 [0.833, 0.97], n=3 | 0.973 |
| 4.92 | Verified fills/s | 0.6 [0.6, 0.6], n=3 | 0.6 |
| 4.92 | Verified p95 latency | 6.91 [6.53, 7.07], n=3 | 6.81 |

## Fixed-node outage

Node 3 was stopped approximately one third into the offer window irrespective of its elected role. Catch-up ends when its post-restart readiness and verification evidence cover the quorum height at relaunch. The verified-height count during outage uses local third-replica timestamps.

| Panel | Seed | Arm | Status | Down (s) | Quorum heights verified while down | Quorum H at restart | Relaunch to ready (ms) | Relaunch to catch-up (ms) | Tail verified fills/s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| primary | 941 | B | complete | 1 | 2 | 19 | 34.8 | 55.1 | 52.5 |
| primary | 941 | C | complete | 1.01 | 2 | 18 | 107 | 316 | 40.2 |
| repeat | 947 | C | complete | 1 | 2 | 18 | 113 | 313 | 40.2 |
| repeat | 947 | B | complete | 1 | 2 | 19 | 34.8 | 56 | 52.5 |

## Elected proposer interruption

With H1 withheld, the controller killed the elected proposer waiting for the body. It released H1–15, awaited three verified H8 events, relaunched the proposer, released H16–18 and waited for four verified H18 events.

| Arm | Status | Victim | Kill to H8 quorum (ms) | Down (ms) | Relaunch to all H18 (ms) |
| --- | --- | --- | --- | --- | --- |
| B | complete | 2 | 9,792 | 9,793 | 3,088 |
| C | complete | 0 | 6,433 | 6,434 | 7,067 |

## Dedicated intact wire diagnostic

Peer UDP payload totals cover the interval from workload release until all four validators verified H18. They include consensus traffic for empty finality carriers and QUIC overhead where applicable. Self-addressed sends are counted separately. The measurement excludes IP/UDP headers. Tracing and the short separate workload affect the rates.

| Arm | Status | Window (s) | Remote peer bytes | Self bytes | Remote bytes/nonempty block | Remote bytes/s |
| --- | --- | --- | --- | --- | --- | --- |
| B | complete | 0.625 | 57,996 | 0 | 3,222 | 92,778 |
| C | complete | 6.19 | 192,161 | 61,023 | 10,676 | 31,063 |

Vote overlap counts all measured-height dispatch events, including multiple rounds, when that validator’s execution frontier was below the proposed height. The first-dispatch data use the distinct canonical-filtered definition above. The timing files and public witness archives support separate reproduction of event reduction and of protocol proof validation.


The trial CSV retains scheduled-to-third-local and scheduled-to-third-controller-observed p50/p95/p99 for each stage, each stage’s tail completion rate, exact release and backlog gates, worker backlog, dispatch counts, and drain duration. Paired ratios use the measured rates without a continuity correction. The diagnostics CSV preserves per-peer traffic.

The independent reduction matched 240 fields across 8 repeat trial records.

![Intact load trials, throughput, latency, backlog and dispatched votes](intact-load.png)

![Within-seed C/B ratios at each offer](paired-effects.png)

## Reproduction

From the repository root, supply the extracted trial directories, the four extracted diagnostic directories under `$DIAGNOSTICS`, and the JSON produced by the independent signed-evidence reduction. The figure renderer requires Matplotlib 3.7 or newer.

```sh
python3 -B experiments/iteration3/comparison/reduce.py \
  --calibration "$CALIBRATION" --primary "$PRIMARY" --repeat "$REPEAT" \
  --diagnostic "$DIAGNOSTICS/leader-B" --diagnostic "$DIAGNOSTICS/leader-C" \
  --diagnostic "$DIAGNOSTICS/bandwidth-B" --diagnostic "$DIAGNOSTICS/bandwidth-C" \
  --independent-metrics "$REPEAT_METRICS" --output "$OUTPUT"
```
