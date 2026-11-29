# Native execution load and asynchronous voting

The experiment asks when a three-height delayed commitment lets consensus overlap native execution on a four-validator network. It uses the integrated release application, protocol and signed-commit verifier from `78ad5e9`. No consensus code or semantics change. Gated voting requires local execution of the current body. Overlap voting requires the prior committed result at height h−3 and permits at most three outstanding heights. Both modes ultimately verify the same height h result using the ordered h+3 anchor. A vote before current execution only establishes dispatch chronology.

## Paired matrix frozen before measurement

Use 49.5 offered blocks/s, the prior iteration’s common middle rate. Each trial issues 16 nonempty warm-up blocks, waits until the third local verified observation at height 11, then releases 128 more blocks at predeclared absolute timestamps. The offered window is 2.586 seconds and post-window drain is recorded. Empty trailing blocks give the final anchors. Fresh signed rosters, processes, SQLite histories and inboxes are generated for every trial. Use a 60-second drain timeout. Keep unsuccessful trials and separate mechanical smoke tests from the panels.

| Condition | Commands per block | Added worker sleep | Offered commands/s |
| --- | ---: | ---: | ---: |
| Baseline | 32 | 0 ms | 1,584 |
| Larger batch | 256 | 0 ms | 12,672 |
| Largest batch | 1,024 | 0 ms | 50,688 |
| Service sensitivity | 32 | 12 ms | 1,584 |
| Service sensitivity | 32 | 30 ms | 1,584 |

Each matched pair receives identical scheduling parameters, input bytes, native CLOB state changes and expected state/ordered-receipt commitments. A maker rests and a taker fills each pair of orders across four books and 16 funded owners. Larger batches increase application and admission work, payload and receipt sizes, historical ID-set growth and commitment cost. They do not isolate matching instructions alone. The preexisting `CLOB_EXEC_DELAY_US` sleeps the native worker before each admitted job, including warm-up and tail blocks. The injected wait consumes wall time with a sleeping thread.

Each operator runs all 30 trials using seeds 809, 811 and 821, both voting modes, and all five conditions. The baseline contributes to both sensitivity comparisons. Pair and within-pair order are randomized independently with seeds 3559 and 3581. A separate single-height-series replay through the same native library measures native evaluator wall and thread CPU costs for each of the nine seed/batch inputs. That component diagnostic excludes inbox admission, signature checking, worker queueing, consensus and sleep. All primary and repeat measurements require separate reserved slots with the same four logical CPUs and 4-CPU cgroup quota. QUIC uses loopback and the 50 ms client option configures its pacemaker.

## Outcomes and acceptance

Primary outcomes are scheduled-to-quorum verified p50/p95/p99 and verified command and fill rates in the final three quarters of the offer. Report ordering, native execution and verified finality separately, the publisher's four-delivery p99, drain time, mean first- and last-quarter scheduled-to-verified backlog, per-validator ordered/unexecuted backlog and maximum admitted/unexecuted backlog. Within each validator, report admitted-to-executed p50/p95/p99, vote lead over that height's local execution clock, and fraction of measured vote dispatches before local execution. Native worker queueing and publication also enter admitted-to-executed time. Use nearest-rank quantiles across the 128 measured heights. Report seed-level ratios and their median and full range, without treating same-seed repetitions as additional independent seeds. For durations use gated divided by asynchronous, and for throughput use asynchronous divided by gated. A ratio above one favors asynchronous operation. A fixed offered rate and a short window support sensitivity comparisons and cannot establish sustained capacity.

Preserve the full input generator and exact hashes, arrivals, QUIC node launch parameters, events, all four public certificate databases and rosters. Recompute each measured body, CLOB result, block ID and h−3 anchor. Verify the signed durable commit witnesses, all four local results, bounded backlog and observed vote frontiers. Each trial with sleep must show at least the injected delay between its local admitted and executed timestamps, and all gated votes must follow local execution. Retain every raw row and failure. For mechanical qualification, use an exogenous seed, 12+8 heights, largest real batch and nonzero worker delay in each mode. Timing from this qualification is excluded.
