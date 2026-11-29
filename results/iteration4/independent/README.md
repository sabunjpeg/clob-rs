# Independent timing reconstruction at 4.92 offered blocks/s

Across the original three workload seeds and the independent fourth seed, each MonadBFT implementation C trial produced a median interval of 302.1–302.9 ms between signed canonical proposals. Bodies arrived every 203.25 ms. In all four trials the largest component was time from proposal dispatch to a third distinct validator dispatching a vote on that signed candidate. It accounted for 96.7–97.2% of total time between consecutive proposals. We found the same-round `ConsensusEvent::SendVote` timer as the actual journaled causal input for 917 of 941 distinct observed first standalone votes at these measured heights. Some nodes did not dispatch a standalone vote for every height. The counts use the three or four observed signers per height and deduplicate repeated sends by the same voter.

| Seed | C proposal interval, median ms | Proposal to third vote, median ms | Third vote to earliest outbound QC, median ms | Outbound QC to next proposal, median ms | Timer-triggered / observed distinct votes |
| --- | ---: | ---: | ---: | ---: | ---: |
| 911 | 302.94 | 294.14 | 4.91 | 3.59 | 234 / 238 |
| 919 | 302.25 | 294.05 | 5.02 | 2.63 | 223 / 232 |
| 929 | 302.69 | 294.93 | 4.68 | 3.27 | 230 / 236 |
| 937 | 302.11 | 293.17 | 5.40 | 3.91 | 230 / 235 |

Each row represents 60 uninterrupted measured heights. All 240 canonical C parent-to-child round steps advanced by exactly one. No measured C round emitted a timeout. B's four histories also advanced one certified view per measured height, and its median interval between third-validator admissions ranged from 202.87 to 203.58 ms. The B records expose admissions and votes at each validator. C additionally records leader proposal and outbound QC timestamps.

For each run we selected the height with the nearest-rank p95 scheduled-to-verified duration and decomposed that **same height**. C spent 5.58–5.86 s between the scheduled release and third admission, 0.62–1.97 ms from third admission to third execution, 0.58–0.60 s from third execution to third local order and 0.64–0.91 s from that order to third H+3-verified result. In B, the four corresponding ranges were 10–19 ms, 0.61–1.16 ms, 0.40–0.42 s and 0.61–0.63 s. These stage timestamps are third distinct validators at each barrier and can come from different nodes. They describe where end-to-end time accumulated. An individual validator's execution duration has a different definition.

The per-height observations establish an exact time decomposition and a direct vote trigger. They cannot assign every microsecond in the proposal-to-third-vote interval to the timer alone. Each sum includes dispatch work and host scheduling. The earliest external QC timestamp is the first recorded outbound signed packet containing the measured block's quorum certificate, in either an advance-round message or the following proposal. The cryptographic certificate can have existed inside a process earlier. All time comparisons use the host's shared monotonic clock.

## Reproduce

Restore the iteration-three public archive according to its instructions. Use Python with `blake3` and `rlp`, as in the signed evidence checker. From the repository root, run the following with `scratch` pointing at the restored comparison root. Each trial's finalized prefix and signatures have a separate full cryptographic audit. The timing checker binds outbound chunks by SHA-256, reconstructs the hash-chained local journal, joins the actual signed subject to the agreed four-local-ledger block, and reads the WAL input ordinal responsible for its outgoing vote. [Archive and signature checks](../../iteration3/comparison/README.md)

```sh
python -B experiments/iteration4/independent/cadence.py "$scratch/cadence" \
  "$scratch"/primary/*-4.92-[BC] "$scratch"/repeat/*-4.92-[BC]
cmp "$scratch/cadence/heights.csv" results/iteration4/independent/heights.csv
cmp "$scratch/cadence/summary.json" results/iteration4/independent/summary.json
```

In the pinned upstream code, the consensus event tag `1` and nested tag `4` decode as `ConsensusEvent::SendVote(round)`. After sending a vote, consensus schedules the subsequent round's vote timer with the chain revision's `vote_pace` and holds a ready vote until that timer fires in the consecutive-round case. The study's version 0.12 parameters specify 300 ms. [Pinned event decoder](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-executor-glue/src/lib.rs#L1043) · [Vote scheduling](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-consensus-state/src/lib.rs#L1253) · [Chain parameters](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-chain-config/src/revision.rs#L134)
