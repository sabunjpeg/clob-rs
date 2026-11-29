# Research issue index

The verified single-market reference is `10f0676aef7ade54572cefff4443b9f21e08af7c`. The historical traces retain their original measured revision. Each issue below contains its acceptance gate and evidence requirements.

| Task | Prerequisites | Deliverable |
| --- | --- | --- |
| [F01](https://github.com/sabunjpeg/clob-rs/issues/8) | PR #1 | Reconcile review fixes, verify latest CI and archive replay; freeze v1 reference and validated integration SHA |
| [F02](https://github.com/sabunjpeg/clob-rs/issues/9) | F01 | Common timed replay of supplied canonical trace |
| [F03](https://github.com/sabunjpeg/clob-rs/issues/10) | F01 | Define experiment configs, evidence schema, run index, status handling and predeclared metrics; preserve v1 evidence |
| [E01](https://github.com/sabunjpeg/clob-rs/issues/11) | F01 | Solar/Foundry and pinned EVM feasibility |
| [E02](https://github.com/sabunjpeg/clob-rs/issues/12) | F01, E01 | Equivalent Solidity CLOB matching and accounting: price-time, maker price, GTC/IOC, partial fills, reservations, rejections, deterministic ID/priority semantics |
| [E03](https://github.com/sabunjpeg/clob-rs/issues/13) | E01, F02 | Pinned REVM execution adapter |
| [E04](https://github.com/sabunjpeg/clob-rs/issues/14) | E02, E03 | Differential tests: exact edge fixture and archived traces, plus generated edge workloads; compare canonical state and ordered receipts/fills/rejections; compare after commands or batches as appropriate, not only final balances |
| [E05](https://github.com/sabunjpeg/clob-rs/issues/15) | E04 | Parallel EVM baseline (PEVM or verified alternative) |
| [E06](https://github.com/sabunjpeg/clob-rs/issues/16) | E03 | Probe actual EIP-7928 support in compatible runtime/client; distinguish builder and receiving-validator validation with verified access metadata |
| [E07](https://github.com/sabunjpeg/clob-rs/issues/17) | E04 for sequential panel; E05 and S06 for optimized panel; F03 | Run RQ1 direct comparisons and stress matrix |
| [S01](https://github.com/sabunjpeg/clob-rs/issues/18) | F01 | Design/version multi-market state, shared collateral, market and account resources, priority assignment and ID/replay semantics |
| [S02](https://github.com/sabunjpeg/clob-rs/issues/19) | S01 | Sequential multi-market oracle and deterministic trace schema; exercise disjoint markets and shared balance contention; per-asset conservation, ordered receipts and exact state checks |
| [S03](https://github.com/sabunjpeg/clob-rs/issues/20) | S02 | Correct static market partitioning; serialize/synchronize shared conflicts in canonical order, test shared-account overspending and cross-market effects |
| [S04](https://github.com/sabunjpeg/clob-rs/issues/21) | S02 | Optimistic scheduler inspired by Block-STM (unless directly reused) |
| [S05](https://github.com/sabunjpeg/clob-rs/issues/22) | S02 | Conflict-specification scheduler inspired by AFT 2025 |
| [S06](https://github.com/sabunjpeg/clob-rs/issues/23) | S03, S04, S05 | Independent differential and concurrency stress tests across workers, seeds, hot markets and account conflicts |
| [S07](https://github.com/sabunjpeg/clob-rs/issues/24) | S06, F03 | Execute paired RQ2 matrix, including graph/retry overhead, worker scaling, market and account contention, block size, throughput and tail latency |
| [C01](https://github.com/sabunjpeg/clob-rs/issues/25) | F01 | HotStuff-2 feasibility probe: pin candidate, inspect protocol and integration interfaces; build/run basic multi-node consensus; verify actual protocol variant and safety assumptions |
| [C02](https://github.com/sabunjpeg/clob-rs/issues/26) | F01 | MonadBFT feasibility probe: pin candidate, inspect execution dependencies and finality/failure semantics; attempt real integration probe |
| [C03](https://github.com/sabunjpeg/clob-rs/issues/27) | S02, C01 (or documented feasible consensus baseline) | Define minimal consensus–execution interface, canonical blocks, validation/commitment semantics and recovery |
| [C04](https://github.com/sabunjpeg/clob-rs/issues/28) | C03 | Four-validator local research network if supported: independent execution and state commitments, real consensus messages, deterministic workloads, node/leader interruption and restart |
| [C05](https://github.com/sabunjpeg/clob-rs/issues/29) | C04 | Execution-gated application mode with explicit gate |
| [C06](https://github.com/sabunjpeg/clob-rs/issues/30) | C05 | Asynchronous mode under same consensus: bounded queues, backpressure, delayed state commitments and validation/recovery; no invalid state transition accepted as final |
| [C07](https://github.com/sabunjpeg/clob-rs/issues/31) | C02, C03, C04 | MonadBFT adapter with same application interface and equivalent pipeline as comparator |
| [C08](https://github.com/sabunjpeg/clob-rs/issues/32) | C05, C06, F03 | Execute RQ3A controlled pipeline comparison; measure ordering, execution and full finalized-fill latency separately, sustainable throughput, backlog, recovery |
| [C09](https://github.com/sabunjpeg/clob-rs/issues/33) | C06, C07, F03 | Execute RQ3B under matched pipeline and equivalent guarantees |
| [R01](https://github.com/sabunjpeg/clob-rs/issues/34) | F03 | Freeze analysis and methodology after pilots, before final comparisons; define sustainable throughput target, sample counts, paired statistics, exclusions, evidence status and figure generation |
| [R02](https://github.com/sabunjpeg/clob-rs/issues/35) | R01; completed experiment panels E07, S07, C08, C09 as available | Independently reproduce each feasible panel from pinned revision/config/traces, preferably in clean environment; check expected outcomes and report variance |
| [R03](https://github.com/sabunjpeg/clob-rs/issues/36) | Reproduced panel(s) from R02 | Generate figures and tables from raw results, include uncertainty and measurement boundaries; separate per-RQ analysis issues |
| [R04](https://github.com/sabunjpeg/clob-rs/issues/37) | R03, per-panel status | Evidence-based answers to each RQ, threats to validity and explicit unanswered parts; final integration PR and documented reproducibility |

Trackers cover [foundation](https://github.com/sabunjpeg/clob-rs/issues/2), [RQ1](https://github.com/sabunjpeg/clob-rs/issues/3), [RQ2](https://github.com/sabunjpeg/clob-rs/issues/4), [RQ3A](https://github.com/sabunjpeg/clob-rs/issues/5), [RQ3B](https://github.com/sabunjpeg/clob-rs/issues/6) and [evaluation](https://github.com/sabunjpeg/clob-rs/issues/7). The [pilot analysis rules](pilot-analysis.md) apply to comparative replay on the cloud host.
