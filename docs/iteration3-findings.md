# Cloud experiments on native order matching and consensus

Four live MonadBFT processes ran the native Rust CLOB, recovered an interrupted validator from local storage and finalized the same fills as the asynchronous HotStuff-family comparator. Two independently keyed qualification runs passed before collection. The matched experiment then completed 30 runs, including two calibrations, four ordinary validator interruptions and a fresh-seed reproduction. Four additional diagnostic runs measured elected-proposer loss and peer traffic. [B/C evidence, protocol and reproduction](../results/iteration3/comparison/README.md)

## RQ3B · Verified fill latency depends on the offered load

Each workload block carried 32 genuine commands and produced 16 fills. The clock starts at the scheduled body release and stops at the third validator to verify the result locally against a finalized H+3 carrier. The independent BLS checks ran offline. Each latency below is the median of the three primary per-trial p95 values. A pass requires prompt body delivery, at least 95% of the offered rate served during the final three quarters of the window, and bounded growth in scheduled but unverified work. [Thresholds](../experiments/iteration3/comparison/PROTOCOL.md) · [Per-seed observations](../results/iteration3/comparison/analysis/trials.csv)

| Offered blocks/s | B · HotStuff-family p95 | C · MonadBFT p95 | B passes | C passes |
| ---: | ---: | ---: | ---: | ---: |
| 1.97 | 11.20 s | 2.56 s | 0/3 | 3/3 |
| 3.28 | 1.85 s | 1.79 s | 3/3 | 3/3 |
| 4.92 | 1.04 s | 7.17 s | 3/3 | 0/3 |

The independent seed reproduced all six pass/fail outcomes. At 4.92 blocks/s, C's mean pending count grew by about 15 blocks from the first to the last quarter. At 1.97, B executed the first measured batch in 9–15 ms, but across all four seeds its signed ledgers jumped from direct commit witness H7 to H31. All 24 measured bodies had arrived before the first verified result. All 24 then verified within 75 ms of that result. This explains how B could report a burst of verified throughput while failing the backlog test at its lowest offer. [Signed certificate spacing and clocks](../results/iteration3/comparison/audits/b-commit-spacing.csv) · [Primary and repeat figure](../results/iteration3/comparison/analysis/intact-load.png)

With an ordinary one-second process interruption, the returning validator caught up in 55 ms for B and 316 ms for C in the primary pair. The repeat measured 56 ms and 313 ms. In a separate elected-proposer test, the three survivors verified H8 in 9.79 s for B and 6.43 s for C after the kill. During a separate 18-block trace, the four validators sent 57,996 remote-peer UDP payload bytes for B and 192,161 bytes for C. C sent another 61,023 bytes to its own endpoints. B transmits signed application identifiers and reads body bytes from its local inbox. C also transmits the full signed Ethereum transaction carrying those bytes. Both consume local publisher input. These differences contribute to the single-run wire totals. [Recovery and wire measurements](../results/iteration3/comparison/analysis/summary.md)

B used its existing QUIC and SQLite paths. C used the pinned upstream MonadState, real consensus messages, BLS voting, upstream block validation and policy, local UDP transport, and a persistent file journal. Both ran the same sequential native matching library, on the same four-CPU AMD EPYC host, with separate keys, sockets and durable state for each validator. The measured differences include the application adapters, transport, persistence and timers. The experiment covers a fixed-body-per-height research workload on loopback. Multi-host network behavior, production validator performance, validator-set changes and general competing application payloads remain outside this dataset. [B implementation](iteration2-consensus-implementation.md) · [C implementation and boundaries](../experiments/iteration3/monad-consensus/README.md)

A later controlled experiment traced the high-offer delay to the tested C chain’s 300 ms vote pace. At the same 500 ms base round timeout, shortening that pace to 100 ms reduced verified-fill p95 from about 7.36 s to 0.84 s across three independently keyed workloads. [4.92 blocks/s follow-up and signed evidence](../results/iteration4/attribution/README.md)

## RQ3A · Heavier native execution benefits from overlap

At 1,024 genuine commands per block, asynchronous voting reduced verified-fill p95 latency by a factor of 2.29 in the primary sweep and 2.78 in the independent repeat. Verified throughput rose by 21% and 25%. The separate held-out seed gave 2.70× lower p95 and 22% higher throughput. Both modes accumulated backlog at that offer. At 32 commands, median throughput was effectively equal. Of 64 runs, one asynchronous trial with an injected 30 ms worker delay stalled during warm-up. Its signed prefix is preserved, and the exact-seed repeat completed. [All paired results, failure and native CPU measurements](../results/iteration3/heavy/README.md)

## RQ1 and RQ2 · Three additional held-out workloads

In Reth, recording a block access list increased first-exposure transaction-stage time at 128 commands by a median factor of 1.21 (three-seed range 1.20–1.22). On identical Amsterdam payloads, the default receiving path took 1.33× the serial receiving time (1.03–1.37). All six fork pairs were checked against their signed transactions and native state and receipt results. [Reth holdouts and controls](../results/iteration3/holdout/README.md)

The sparse optimistic scheduler ran 2.09× faster than its original implementation on uniform workloads and 3.94× faster on hot-book workloads. Direct sequential matching remained faster than the four-worker optimistic path. The independent review reproduced full state and ordered receipts for all 42 method/workload cells and reconstructed 84 timed observations. [Scheduler measurements](../results/iteration3/holdout/analysis/scheduler.csv) · [Independent economic and measurement checks](../results/iteration3/holdout-audit/README.md)
