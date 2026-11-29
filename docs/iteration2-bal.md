# Block access list generation and receiving on four books

Reth 2.11.0 built valid blocks from signed ExchangeV2 transactions on both Osaka and Amsterdam. Each Amsterdam payload was executed by two separate receiving processes, first with the default BAL-aware executor or its serial counterpart in randomized order. Native and EVM exchange balances, holds, supply, used IDs, per-book sequences and every resting order agreed. Every on-chain receipt had the expected status and ordered fills. A separate transaction-stage experiment recovered all return values and rejection reasons and matched the complete native receipts. The 12 input cases contain 960 measured command positions. The 32-command input for each seed is a prefix of its 128-command input. [Frozen protocol and reproduction](iteration2-bal-protocol.md)

## Findings

Amsterdam's binary BAL occupied a median **14,373.5 bytes** across the six 32-command blocks (range 13,103–14,968), and **39,196 bytes** at 128 commands (38,379–41,224). Each BAL contained nine accounts. The median number of storage write sets rose from 192.5 to 517.5. Carrying the hex-encoded BAL and fork-specific fields enlarged the compact JSON payload by a median 28,789 and 78,435 bytes. The independent run produced byte-identical archived genesis, parent, and both sibling payloads for all 24 seed/size/fork combinations. [Exact original payloads](../results/iteration2/bal/original) · [Independent payloads](../results/iteration2/bal/independent)

Each table entry is the median of six paired ratios, given as **original / independent**. A ratio above one means the numerator took longer. Pairing is within seed, size and cache position. The final column compares two complete valid fork-specific systems.

| Commands | Workload exposure | Amsterdam core generation on/off | Amsterdam receiver default/serial | Builder + receiver, Amsterdam default/Osaka serial |
|---:|---|---:|---:|---:|
| 32 | First | 1.34 / 1.32 | 1.30 / 1.20 | 1.29 / 1.33 |
| 32 | Repeat | 1.28 / 1.25 | 1.50 / 1.37 | 1.36 / 1.31 |
| 128 | First | 1.23 / 1.23 | 1.38 / 1.43 | 1.16 / 1.20 |
| 128 | Repeat | 1.23 / 1.17 | 1.21 / 1.25 | 1.31 / 0.97 |

The isolated evm2 recording path increased median transaction-stage duration in both runs at both sizes. On the 128-command first exposures, canonical sorting took a median 0.054 / 0.068 ms and RLP encoding plus Keccak took 0.174 / 0.164 ms. Reth's default Amsterdam receiving path also took longer than its serial path on the median matched block in every stratum. The full builder-plus-receiver result was less stable. At 128 commands on repeat exposure, the per-seed ratios spanned 1.02–4.96 in the original and 0.49–1.32 in the independent run.

![Paired Reth generation, receiving, and wire size across two workloads and exposures](../results/iteration2/bal/bal-comparison.png)

Points show six-seed medians. Bars show the observed minimum and maximum. The 128-command repeat result illustrates the variation on this host. [Machine-readable medians and ranges](../results/iteration2/bal/summary.json)

### Resource and component observations

At 128 commands on first exposure, the original / independent medians in milliseconds were as follows. The sum column is calculated per observation before taking the median. This makes it possible for the sum of separate stage medians to differ from the median sum.

| Full-node path | Builder wall | Receiver wall | Internal receiver execution | Postexecution validation | Builder + receiver wall | Builder + receiver CPU | Receiver process peak MiB |
|---|---:|---:|---:|---:|---:|---:|---:|
| Osaka serial | 8.93 / 9.22 | 14.09 / 13.47 | 9.62 / 8.40 | 0.004 / 0.004 | 26.46 / 22.73 | 71.82 / 67.43 | 168.8 / 168.2 |
| Amsterdam serial | 13.67 / 11.08 | 13.54 / 12.83 | 9.69 / 8.74 | 0.140 / 0.142 | 27.08 / 24.04 | 71.86 / 65.85 | 170.2 / 171.5 |
| Amsterdam default | 13.67 / 11.08 | 19.60 / 17.97 | 12.23 / 12.62 | 0.160 / 0.140 | 32.05 / 28.58 | 81.81 / 79.30 | 187.2 / 188.0 |

Reth's internal postexecution timer includes the rebuilt BAL commitment and remaining postexecution consensus rules. It overlaps the external receiver duration. Process CPU sums work across threads. Peak RSS covers the lifetime of the hydrated process. The raw records retain before/after RSS, internal timings and audited block hashes. The runner requires each Engine API response to contain VALID and that exact block hash before it records a sample. The row summaries for 32 commands and warmed-process siblings are in the same results file. [Component summaries](../results/iteration2/bal/summary.json)

## Measurement boundaries

Each measured full-node call began after the 132-transaction setup parent was built and adopted. The repeat used an alternative valid child of the same parent. It repeated the same signed bytes, producing a new block hash through a one-byte extra-data change. Every engine call incremented both the internal execution and total-validation counters. The receiving paths each rebuilt and checked the BAL commitment. Audits ran after the timed siblings. The full-node builder and receiver times include synchronous localhost JSON-RPC, decoding and caller-side inclusion or status checks. The sum models those two stages in series. Each full payload, its genesis and parent setup are archived. [Original raw observations](../results/iteration2/bal/original/observations.jsonl) · [Independent raw observations](../results/iteration2/bal/independent/observations.jsonl)

Both chains used identical EIP-155 signed legacy transactions and the same 2 gwei gas price, 500-million block gas limit and fee beneficiary. Fork gas accounting changed the parent-derived base fee to 772,901,709 wei for Osaka and 786,059,680 wei for Amsterdam. At 128 commands the median block gas used was 15,841,748.5 on Osaka and 29,376,000 on Amsterdam. Changes in gas, trie updates, RPC carriage and the fork's other rules contribute to the full-node difference. The same-fork receiving comparison isolates Reth's execution-path choice for a given payload. The same-fork core comparison isolates BAL recording, canonicalization and commitment for the transaction stage. The core uses a fixed 1 gwei base fee and omits block-level system calls and tree roots, so its generated bytes and absolute timing have a different boundary.

The deployed runtime traded across four synthetic books with shared collateral. A single funded sender relayed all signed business commands. All processes ran with affinity to four CPUs in one cloud allocation. First touch refers to the first measured workload after parent hydration. The kernel page cache persisted across processes. These measurements cover builder and payload-validation behavior on this workload and client release. Network propagation, consensus, transaction-pool selection, block arrival queues and exchange order admission fall outside the timing boundary.

## Rebuild the comparison

The raw manifests record the commands, frozen source, tool hashes and runtime environment for both executions. Rebuild the paired summaries and figure with Python 3 and Matplotlib 3.10.8.

```sh
python3 experiments/iteration2/bal/summary.py \
  results/iteration2/bal/original results/iteration2/bal/independent results/iteration2/bal
```

The summary driver checks the randomization orders, all expected input keys, source and executable identities, archived payload digests, signed transaction ordering, core gas and receipt identity, same-fork receiving state, and byte-for-byte equivalence of both runs' payload archives. [Original manifest](../results/iteration2/bal/original/manifest.json) · [Independent manifest](../results/iteration2/bal/independent/manifest.json)
