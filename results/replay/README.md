# Native supplied-trace acceptance run

Measured source `6d0bf88a46dfe9b89612c8e2e3a94cc4a7a4c4f1` passed the native workspace checks and the release entry-point checks below on Codex Cloud. Build and feasibility work shared the host. The recorded nanoseconds have no role in accepting or comparing runtimes. These seven directories preserve the original `run.json` and `status.json` bytes. Each report includes the source, revision, executable, machine, config and run ID.

| Run | Input | Observed result |
| --- | --- | --- |
| balanced-generated, balanced-supplied | Seed 41 balanced v1 archive | 10,000 commands per repetition, 7,000 successful placements, 3,000 cancellations and 2,000 fills |
| cancellation-generated, cancellation-supplied | Seed 41 cancellation-heavy v1 archive | 10,000 commands per repetition, 4,000 successful placements, 6,000 cancellations and 500 fills |
| edge-supplied | Hand-calculated six-command v1 fixture | Both fixed digests matched across all three repetitions |
| noncanonical-control | Same fixture with a trailing newline | Process failed before timing with a canonical byte error |
| wrong-genesis-control | Same fixture with its initial-state hash replaced by 64 zeros | Process failed before timing with an initial state digest error |

For both profile pairs all three repetitions agreed with the historical evidence on input bytes, genesis, final state, ordered receipts and complete counts. The temporary paths in the literal command refer to inputs that the verification script recreates. It decompresses each original archived trace, writes a config relative to it, and constructs the two altered fixtures exactly. To rerun on a clean checkout, execute the following from the repository root with the pinned Rust toolchain.

```bash
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
python3 experiments/verify_examples.py
python3 experiments/verify_timed_replay.py
```

The first three checks passed with 19 workspace tests. The archive and timed entry-point verifiers passed, including both expected nonzero exits. The latter prints fresh run IDs and report paths.

[Foundation tracker](https://github.com/sabunjpeg/clob-rs/issues/2)

## Retention checks after independent review

The first run identified a gap in evidence for unparseable inputs. At measured revision `9f1e54d`, the release verifier passed five successful runs and three failure controls. The directories under `input-retention/` preserve the failed bytes, reports and process status for the trailing-newline, wrong-genesis and truncated-JSON cases. For each, the verifier compared the archived bytes to the entire original input and recomputed its SHA-256. Truncated JSON failed before the harness could identify a seed. Use the same reproduction commands above.
