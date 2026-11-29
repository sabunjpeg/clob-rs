# Independent PEVM and Reth verification

On 29 November 2026, a second worker executed the three PEVM fixtures and a new Reth builder/two-receiver cycle from a fresh checkout of `85f87b339cd23fe5506190daec35362b267041e5` on the same four-CPU/16-GiB cloud host. The run used the independently built v1 native binary at `10f0676`, the retained PEVM debug binary and Solar compile artifact, and Reth 2.11.0. The new JSON records the SHA-256 of each observed executable and the compiled contract file. This independently reran the integrations using shared build artifacts. The workload SHA and method configuration match the original probe.

| Input | Replay commands | EVM transactions checked, including setup and getters | Result |
| --- | ---: | ---: | --- |
| Hand-calculated edge | 6 | 32 | Native initial state, ordered receipts and final state match. Sequential and parallel EVM transitions match. |
| Balanced archive | 10,000 | 39,382 | All original semantic and per-transaction comparison fields match. |
| Cancellation-heavy archive | 10,000 | 46,582 | All original semantic and per-transaction comparison fields match. |

An independent pass also recomputed Keccak-256 for each of the ten serialized signed transactions and for the 1,443-byte serialized BAL, verified the BAL SHA-256, and matched both receivers’ state and receipt roots and `latestValidHash` to the raw payload. The newly built Amsterdam payload, execution requests and all original observation fields matched the stored fixture. Both fresh receiver databases returned `VALID` for the new payload. This is full payload validation on a local execution client and carries no consensus-finality measurement. [Reproduction commands](../../../docs/parallel-evm.md) · [Original payload](../amsterdam-payload.json)

The three PEVM invocations used `python3 experiments/parallel-evm/pevm_probe.py PEVM_BIN V1_BIN COMPILED TRACE WORKERS` with workers `4`, `2` and `2` respectively. Both larger inputs were decompressed independently from the repository archives. The Amsterdam invocation used `python experiments/parallel-evm/bal_probe.py RETH COMPILED crates/clob-rs-workload/tests/fixtures/edge-v1.json --save-payload /tmp/independent-payload.json` in the pinned `bal-requirements.txt` environment. No functional duration from these runs entered a throughput estimate.
