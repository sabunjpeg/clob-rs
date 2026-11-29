# Why MonadBFT fell behind at 4.92 blocks/s

The original four-validator MonadBFT research deployment used the pinned revision’s **300 ms vote pace**. At 4.92 blocks/s, the publisher released one new body every **203.25 ms**. The measured gap followed that mismatch. Shortening the pace while matching the original base round timeout eliminated the growing queue on all three new workload runs. All runs used the genuine consensus state machine, normal Ethereum carrier checks, the native Rust CLOB, durable journals and a finalized H+3 commitment.

## Change to one timing mechanism

The table gives scheduled-release-to-third-verified-fill p95. Each primary column is one workload seed. The third column uses an independently operated fresh seed, with its own keys and storage. All values are seconds. The B and C stock rows use the exact original release binaries.

| Implementation | Vote pace / delta | Seed 911 | Seed 929 | Independent seed 1451 |
| --- | --- | ---: | ---: | ---: |
| B · HotStuff-family, original | B defaults / 50 ms | 1.037 | 1.038 | 1.037 |
| C · MonadBFT, original | 300 / 50 ms | 7.369 | 7.364 | 7.370 |
| C · rebuilt default | 300 / 50 ms | 7.376 | 7.363 | 7.352 |
| C · same 500 ms base timeout as rebuilt default | 100 / 100 ms | 0.841 | 0.840 | 0.839 |
| C · longer timeout, original pace | 300 / 100 ms | 7.374 | 7.166 | 7.335 |
| C · shorter pace | 100 / 50 ms | 0.857 | 0.841 | 0.844 |
| C · near the 203.25 ms offer interval | 200 / 50 ms | 1.228 | 1.193 | 1.202 |
| C · longer pace | 400 / 50 ms | 13.582 | 13.668 | 13.582 |

On the equal-timeout pair the shorter vote pace cut p95 by 6.51–6.54 seconds (88.6%) across the three seeds. B and the 100 ms and 200 ms C configurations passed the preregistered finite-window delivery, throughput and backlog criteria on all three seeds. The 300 ms and 400 ms configurations accumulated work on all three. Changing delta alone at 300 ms did little to p95. The study fixes the base timeout for one contrast; the upstream admissible timestamp window also depends on delta and vote pace. [Paired estimates and controls](analysis/summary.md) · [Protocol](../../../experiments/iteration4/attribution/PROTOCOL.md)

![Time to execution and verified fills for each successive block](analysis/height-delays.png)

## What happened between two blocks?

In the original four high-load C trials, signed proposal intervals had medians of 302.1–302.9 ms. From proposal to a third distinct voter, the medians were 293.2–294.9 ms. From that vote to the first observed outgoing quorum certificate they were 4.7–5.4 ms, and from the certificate to the next proposal they were 2.6–3.9 ms. Of 941 distinct observed validator votes for the measured canonical blocks, 917 traced directly to the same round’s `SendVote` timer input. No measured certified round was skipped. In B, median first-vote spacing tracked the 203 ms offer. [Per-height signed reconstruction](../independent/README.md) · [Pinned upstream code and configuration](../pacing/README.md)

At each C trial’s actual p95 block, 5.58–5.86 seconds had already passed from scheduled release to admission on the third validator. From third admission to third execution completion took 0.62–1.97 ms at those same heights. At the fresh 100 ms setting, proposals instead tracked the roughly 203 ms publisher interval at this offered load. The delayed H+3 commitment adds finality time after execution. Most of the original seven seconds had accrued earlier. These intervals join actual timestamps at the selected height rather than subtracting unrelated percentiles. [Per-height observations](../independent/heights.csv)

The same effect appears under continuous demand. With 24 blocks/s offered on a separate seed, the H12–H40 mean interval between third-verified blocks was **103.0, 202.5, 302.8 and 402.8 ms** for 100, 200, 300 and 400 ms vote paces. Those intervals correspond to **9.71, 4.94, 3.30 and 2.48 blocks/s**. At the original 300 ms setting, 59 successive arrivals spaced at 203.25 ms can thus accumulate roughly 5.9 seconds of delay. Every probe retained queued, delivered work during the measurement. [Capacity estimates and figure](analysis/summary.md)

## CPU and storage

With the original 300 ms pace and 4.92 blocks/s offered, the instrumented validators together consumed 0.228 CPU cores on the four-CPU host. The event loops spent 91.24% of aggregate validator wall time sleeping. Input WAL handling took 4.05%, consensus state updates 2.04%, ledger operations 1.16% and proposal preparation including retries 0.014%. All 160 observed vote timers in the sampled window fired, on average 0.43 ms after their deadlines. No round-timeout timer fired in that window. The 100 ms instrumented control consumed 0.285 cores and spent 88.58% of aggregate wall time sleeping. These counters describe their separately profiled seed-911 runs. The upstream state-update category includes proposal and native admission checks. [Counters and sampling boundaries](../../../experiments/iteration4/profile/README.md) · [Measured profiles](profiles)

A separate syscall tracer on the original releases observed 8,073 successful sync calls for C during the offer, against 264 for B. The mean share of a validator’s wall time inside those calls was 6.20% for C and 0.42% for B. Tracing also changed C’s p95, from 7.369 s untraced to 4.429 s traced on the same seed. Mean proposal spacing changed from 302.8 to 255.6 ms. Same-round timer inputs produced 157 of 198 observed distinct canonical votes under tracing, versus 235 of 238 untraced. Both sequences had zero skipped certified rounds. In the traced case, 41 newer ready votes were released when the preceding round’s local timer fired. Individual validators still spaced their votes at least 302 ms apart, while quorum participation rotated more often. Thirty-one of 59 adjacent-height pairs shared only two observed voters under tracing, compared with zero such pairs in the untraced run. The system-call observations therefore use their own time window and the primary latency estimates use untraced runs. Disk persistence contributes real cost on this cloud filesystem. The equal-timeout and saturated interventions retained that persistence and still produced the pace-dependent change. [Syscall observations and perturbation](../sync)

## Scope and reproduction

All four validators ran on one AMD EPYC x86-64 host with four CPU equivalents and 16 GiB memory. B used QUIC and SQLite. C used real MonadBFT votes, an Ethereum transaction carrying the batch, and local UDP transport and persistent journals. The vote timer arms a validator’s subsequent round. Its value alone does not guarantee an exact interval between global quorum certificates under all schedules, signer sets or network conditions. Across all 27 fresh C runs in the main campaign, all 1,540 measured heights directly extended the preceding certified round. Four timeout senders appeared at one measured height in one run. These single-host measurements explain the observed configuration’s behavior. Production timeout selection also depends on network latency and fault conditions.

The frozen experiment comprises 24 paired-condition load runs, four capacity probes and two in-process profiles. The two external syscall runs have their own archives. Replaying the main campaign verified 218 HotStuff-family aggregate signatures and 1,913 Monad quorum certificates. The independent repeat reduction matched all 280 checked timing and provenance fields. Rebuild the fresh workload, restore the signed public evidence or regenerate the numeric tables and figures using the linked commands. [Measured data](raw) · [Independent signed reports](audits) · [Reproduction instructions](../../../experiments/iteration4/attribution/evidence.md)

During shutdown of one 200 ms run, node 2 left a 49-byte prefix of the next journal frame. The audit retains its digest and validates the preceding 1,905 complete frames. The committed H71 carrier and all 68 workload results were proved from complete records. [Public signed report](audits/primary/911-C200-d50.json)
