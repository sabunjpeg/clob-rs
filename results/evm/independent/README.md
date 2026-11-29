# Independent verification of the sequential native and EVM comparison

A fresh checkout of `235d02ece9d134df341ee85c6d09d30779dc660d` downloaded and verified the pinned Solar release, compiled the Solidity contract and rebuilt the release REVM adapter using the documented build script. The verifier reran the edge fixture, both archived profiles and eight generated edge seeds. The two 10,000-command traces matched all archived digests. Every one of the 20,966 commands in the suite produced the same ordered receipt in both engines. For traces of at most 200 commands the verifier also compared the canonical snapshots after each command. The 11 raw observations, versions and resource limits are in `standard-suite.json`.

Two additional inputs exercise cases chosen independently of the implementation. Both start with an empty book, an independently encoded genesis hash and one command per batch. The native v1 replay at `9f1e54d` supplied the separate reference records. The adapter at `235d02e` checked the native and EVM receipts and complete snapshots after each of these 27 commands.

| Fixture | Commands | Business rejections | Fills | Cases exercised |
| --- | ---: | ---: | ---: | --- |
| heap-rollback | 15 | 3 | 5 | Heap removals, same-price FIFO, partial maker execution, later self-cross after provisional fills and ID rollback |
| max-width | 12 | 8 | 1 | Zero and maximum order IDs, full-width settlement, multiplication overflow, rejection priority and authorization |

The input, initial-state, final-state and receipt hashes agreed between each pair of raw outputs. The rejection histogram matched across both runtimes and the directed inputs collectively exercised all nine v1 reasons. A noncanonical trailing newline caused a nonzero exit before execution. The compiler labels its code generation experimental. These tests cover the admitted v1 command envelope on an in-memory VM.

## Reproduction

From a checkout containing these evidence files, build and check the same code paths with the project toolchain. Use a fresh report path.

```bash
experiments/evm/build.sh
python3 experiments/evm/verify.py target/evm-tools/independent-check.json
cargo build --release --locked -p clob-rs-bench
for trace in experiments/evm/review-fixtures/*.json
do
    target/release/clob-rs-bench --replay "$trace"
    target/evm-build/release/clob-evm verify target/evm-tools/compiled.json "$trace"
done
```

Each fixture name matches its `.evm.json` and `.native.json` outputs. For the reporting control, the reviewer removed exactly `emit Trade(id, maker.price, lots);` from a disposable copy of the contract, recompiled it with the same flags, and verified the edge fixture against that bytecode. The verifier returned exit code 1 at position 3, where the expected fill was missing. The control report preserves the actual exit and diagnostic. To reconstruct the identical source checksum, replace that statement with `// Deliberately omit the fill event for the verifier control.` and leave the rest of the file intact.

These are correctness results. The throughput comparison requires separate, serialized measurement and reproduction.

[Cross-runtime differential issue](https://github.com/sabunjpeg/clob-rs/issues/14) · [Reproduction issue](https://github.com/sabunjpeg/clob-rs/issues/35)
