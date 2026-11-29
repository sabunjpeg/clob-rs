# Where the four validator processes spent time

At an offer of 4.92 blocks/s, the four profiled validator processes used a combined 0.228 CPU cores with 300 ms vote pacing and 0.285 cores with 100 ms pacing. Event-loop sleep accounted for 91.24% and 88.58% of sampled validator wall time. All four validators stayed below 0.08 cores in both runs. These two diagnostics used identical seed-911 workloads, 50 ms pacemaker delta and separate fresh four-validator networks.

| Whole intervals inside the scheduled offer | 300 ms vote pace | 100 ms vote pace |
| --- | ---: | ---: |
| Offered validator time covered | 99.63% | 98.92% |
| Node 0 CPU cores / event-loop sleep | 0.0571 / 91.50% | 0.0733 / 88.44% |
| Node 1 CPU cores / event-loop sleep | 0.0559 / 90.94% | 0.0682 / 88.49% |
| Node 2 CPU cores / event-loop sleep | 0.0559 / 90.95% | 0.0725 / 88.78% |
| Node 3 CPU cores / event-loop sleep | 0.0592 / 91.57% | 0.0707 / 88.63% |
| Scheduled SendVote timers / actual fires | 160 / 160 | 244 / 244 |
| Average / maximum vote-timer fire lateness | 0.429 / 4.417 ms | 0.207 / 0.492 ms |
| Pacemaker duration / number fired | 500 ms / 0 | 300 ms / 0 |
| Sleep calls with a pending vote timer | 138,167 of 138,167 | 69,310 of 133,163 |
| Sleep while a proposal request was pending | 0.00% | 21.00% |
| Last upstream readiness p50 by node, ms | 12, 12, 12, 289 | 203, 203, 203, 203 |

The timer requests exactly matched the selected vote pace in every recorded case. With the 300 ms configuration, all recorded event-loop sleep overlapped an installed vote timer. At 100 ms, the overlap covered about 46.13% of validator time. Sleep timestamps are sampled twice for the overlapping counter. This added about 0.018 percentage points to the raw 300 ms overlap estimate. The per-sleep counts identify the complete overlap in that arm. The readiness gauge is the original five-minute rolling per-validator measure of elapsed time from timer start until a consecutive-round vote qualifies. Its value can include prelude. The fourth validator's 289 ms median in the 300 ms arm is retained in the table.

| Operation | 300 ms share of validator time | 100 ms share | Mean wall time per call, 300 ms / 100 ms |
| --- | ---: | ---: | ---: |
| Input WAL persistence | 4.05% | 4.30% | 352 / 347 µs |
| Ledger commit or fetch | 1.16% | 1.75% | 884 / 866 µs per commit |
| Store signed outbound bytes | 0.79% | 0.96% | 878 / 686 µs |
| Fence signed outbound bytes | 0.11% | 0.17% | 178 / 171 µs |
| Complete router publish | 0.96% | 1.21% | 1,068 / 862 µs |
| All state-machine updates | 2.04% | 3.35% | Proposal-message updates 3.525 / 4.591 ms |
| Preparing a proposal, including unavailable retries | 0.014% | 0.192% | Successful preparations 175 / 181 µs |

The four measured storage calls in the first four rows used 6.12% and 7.18% of sampled validator time. Router publication includes the signed-byte store and fence. Repeated identical writes or fences can return via their idempotent paths. The individual calls therefore give inclusive persistence costs at their public boundaries. Native callbacks accounted for another 0.109% and 0.143% at commit. Synchronous validation and native admission performed inside a state-machine update are included in that update. These measurements do not isolate physical disk time or native worker CPU from the rest of a process.

Both rows were traced in separate paired diagnostics. The full signed runs and capacity controls supply the service and latency estimates. The profile reducer reports complete interval coverage, raw call counts and per-node gauges for reproduction. [300 ms report](911-C300-d50.json) · [100 ms report](911-C100-d50.json) · [Reducer and counter definitions](../../../../experiments/iteration4/profile/README.md)
