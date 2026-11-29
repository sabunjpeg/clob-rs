# Cloud experiment findings

The [second research iteration](iteration2-findings.md) adds paired EIP-7928 measurements, scheduler ablations, four-validator execution-finality experiments, and native MonadBFT integration evidence. The first iteration and its independent repeats are retained below.

These development experiments ran on a single shared AMD EPYC 9V74 Linux host with a quota of four CPU equivalents and 16 GiB. Component comparisons used fresh state, identical canonical inputs and ordered receipt checks. Each primary timing panel held an exclusive slot among the research workers. Another researcher reproduced the comparisons in a clean checkout. The question trackers link the code reviews, CI and open dependencies.

## RQ1 · Native and EVM execution

On four single-market synthetic profiles, native Rust replay completed the same CLOB transitions in a fraction of the elapsed time of the Solidity/REVM adapter. Each pair processed 10,000 commands at one worker. The sequential comparison charges the EVM arm for ABI calls, VM execution, journaling, gas accounting and receipt decoding. Both arms include ordered receipt construction and exclude setup, persistence, state-root calculation and networking. The ratio measures these concrete implementations and envelopes. [Implementation and measurement boundary](evm-replay.md) · [RQ1 tracker](https://github.com/sabunjpeg/clob-rs/issues/3)

| Profile | Native commands/s | EVM commands/s | Paired EVM/native elapsed time | Independent repeat |
| --- | ---: | ---: | ---: | ---: |
| Balanced | 3,335,163 | 44,663 | 75.09× [72.08, 75.83] | 72.77× |
| Cancellation-heavy | 3,508,397 | 49,964 | 69.84× [67.03, 70.63] | 69.43× |
| Aggressive | 2,879,538 | 34,176 | 84.70× [82.27, 89.90] | 82.48× |
| Cancellation surge | 3,185,959 | 46,997 | 68.99× [62.73, 70.98] | 67.35× |

Rates are medians across six seeds. Ratios are medians of within-seed elapsed-time ratios. Brackets give 95% paired seed-bootstrap intervals. Depth and mix vary together between profiles. Initial/final state, receipt and gas checks agreed on all 48 timing rows of the reproduction. CPU time, process high-water RSS and EVM gas are available per profile. [Figure](../results/paired/rq1-runtime.png) · [Tables](../results/paired/rq1-summary.csv) · [Original observations](../results/paired/rq1/raw.jsonl) · [Reproduction](../results/reproduction/rq1-repeat)

**Real scheduled arrivals.** A separate producer admitted batches independently of service. At a common offer of 38,800 commands/s, native passed the finite-window completion, latency and backlog criteria on all three seeds in both sweeps. EVM passed on one seed initially and zero on the repeat. At a separately frozen lower offer of 11,400 commands/s, EVM passed all three seeds both times. Median scheduled batch p95 was 2.80 ms and 3.05 ms respectively there. At 57,000 commands/s EVM passed zero seeds both times. Short measurement windows and variable near-threshold classifications preclude a production capacity estimate. [Original arrivals and completions](../results/evm/load) · [Independent reconstruction](../results/evm/load/reproduction)

**Parallel EVM and the one-book control.** On the two 10,000-command archived inputs, native static scheduling at four workers completed approximately 173k and 105k commands/s. Four-worker PEVM completed approximately 34k and 33k commands/s. Each parallel method was slower than its own sequential reference. These two fixed traces use one book and a single EVM sender. Repeat dispersion on an identical trace measures a different source of variation from a seed-level interval. [Paired one-book observations, repeat and figure](../results/parallel-evm/one-book)

**Parallel native and EVM execution across four books.** Native Rust and the Solidity variant shared the same account ledger, global ID policy, synthetic markets and workload bytes. The EVM arm used per-owner senders in this panel. Each of three contention profiles paired six seeds across seven configurations. All 126 original cells and 126 independently ordered repeat cells agreed on semantic results and EVM gas. The two runs used the same pinned optimized executables.

| Four-worker static native / parallel EVM command rate | Median within-seed ratio | 95% seed interval | Independent repeat |
| --- | ---: | ---: | ---: |
| Uniform | 8.03× | 6.59–8.45× | 7.20× |
| Hot book | 17.18× | 14.56–23.80× | 15.60× |
| Shared owners | 31.11× | 25.08–31.75× | 27.68× |

The native static scheduler used serial fallback for every shared-owner batch. On all three profiles, switching native to the conflict-graph scheduler made it slower than PEVM in the primary collection. PEVM’s uniform four-worker speed relative to its own sequential reference changed from 0.88× to 1.05× on repetition. The choice of native scheduler changes the cross-runtime result. [Four-book methods, figure, raw observations and paired analysis](../results/parallel-evm/four-books) · [Differential correctness gate](evm-markets.md)

**Optional block access lists.** A real Amsterdam Reth builder produced a 1,443-byte EIP-7928 block access list. Two fresh receiver databases validated the same payload and agreed on the state and receipt roots. This establishes builder and receiver compatibility for the exchange fixture. Comparative BAL execution speed remains unmeasured. [Payload and observations](../results/parallel-evm/amsterdam.json) · [Independent procedure](parallel-evm.md)

## RQ2 · Native scheduling

Four books trading a common asset pair shared an account ledger and globally consumed accepted IDs. Scheduling preserved within-book price/time priority and absolute receipt order. Each trace contained 1,536 commands. Across five workload settings and six seeds, all 300 method/worker observations matched the sequential oracle. The independent run matched all 300. [Issue and methodology](https://github.com/sabunjpeg/clob-rs/issues/4) · [Original raw matrix](../results/scheduling/primary) · [Reproduction](../results/reproduction/rq2-repeat)

At four workers on uniform books and blocks of 64 commands, median sequential/scheduler elapsed-time ratios were **0.140×** for static market partitioning, **0.015×** for optimistic execution and **0.014×** for the conflict graph. All three took longer than the in-place sequential path. Static partitioning reached 0.418× on the shared-account profile, where it could fall back to canonical serial execution. The optimistic implementation copied private working sets and retried stale reads. Graph construction, level barriers, copying and ordered publication were included in elapsed time. These implementations adapt ideas from Block-STM and conflict specifications. Their results do not measure the published algorithms themselves. [Figure](../results/paired/rq2-scheduling.png) · [Table with block p95, planning, retries and fallback](../results/paired/rq2-summary.csv)

**Scheduled arrivals.** The primary and independent sweeps each executed 480 combinations of method, rate, seed and workload. Their semantic outcomes agreed on all 480, and finite-window pass/fail agreed on 449. For uniform sequential execution, the highest tested offer passing on all six seeds fell from 524,288 to 262,144 commands/s on repetition. Several conditions never passed on all six seeds within the frozen rate grid. The per-rate fractions and drain behavior are more informative than a single capacity figure for this short pilot. [Load data and figure](../results/scheduling/load-primary) · [Independent event reconstruction](../results/reproduction/rq2-open-repeat)

## RQ3A and RQ3B · Consensus and execution finality

Four independently keyed HotStuff-2 prototype processes agreed through height 5, the surviving three through height 11 during the outage, and all four through height 16 after restart. Each active replica's complete prefix was checked at each checkpoint. A separate run committed the digest of a 10,000-command trace. Four fresh observers verified the input and reproduced its balances, orders and receipts. These are ordering, recovery and observer-replay measurements. The signed proposal bound the input; the observers computed execution results after voting. [Probes and build identities](consensus-feasibility.md) · [Recovery figure](../results/consensus/2026-11-29/checkpoints.svg)

**RQ3A remains open.** Gated and overlapping modes need a common rule defining the execution root, which height a vote covers, the maximum lag, and how replicas restore pending work. The examined clients do not currently vote on the native result. No finalized-fill time or pipeline advantage was measured. [Application interface and gating decision](https://github.com/sabunjpeg/clob-rs/issues/27) · [Pipeline experiment](https://github.com/sabunjpeg/clob-rs/issues/32)

**RQ3B remains open.** Pinned MonadBFT QC and deferred-ledger state tests passed. Four consensus states also exercised the upstream Raptorcast test with simulated transport, test signatures and a mock ledger. The full Monad node build encountered native compiler/header prerequisites; the host lacked writable huge-page and UDP settings required by the documented deployment. A matched native application, live validators and equivalent full finality remain prerequisites for a protocol comparison. [Raw diagnostics](../results/consensus/2026-11-29) · [Protocol comparison](https://github.com/sabunjpeg/clob-rs/issues/33)

## Reproduce and extend

Use the pinned Rust toolchain and Cargo lockfiles. The one-market native reference is `10f0676`. The sequential Solidity panel measured `235d02e` using Solar 0.3.1 and REVM 19.7.0 on Cancun. The bounded scheduling panel measured `b19e9d0`. Each manifest identifies its release binary, source, inputs, affinity and timing boundaries. For bounded RQ1, build the two executables in a clean checkout of the measured revision and run the integrated `experiments/paired/rq1.py` driver with that checkout as its `repo` argument. Its frozen driver revision was `8733a73`. Use the source SHA and configuration in each separate open-loop or optimized run manifest to rebuild that panel. The integrated checkout can also regenerate figures directly from the saved raw runs. [Experiment matrix and figure commands](../experiments/paired/README.md) · [Independent verification scripts and results](../results/reproduction/README.md) · [Full dependency index](issue-index.md)

A controlled follow-up should hold hardware, memory, runtime versions and process affinity fixed and repeat paired traces across independent machines. Freeze longer arrival, measurement and drain windows after calibration and before collection. Include persistent state and comparable application-finality rules before making validator-throughput claims. Requests for infrastructure and changes to voting semantics require owner review. The historical v1 rates and the new observations retain their separate source revisions.
