# Parallel EVM and block access lists

## PEVM on Cancun

The native v1 oracle and PEVM produced identical initial states, final states and ordered business receipts on the six-command edge fixture and both 10,000-command archives. Each PEVM call also compared REVM 38's sequential result with PEVM's parallel result, including return or revert bytes, cumulative gas, logs and account/storage transitions. The counts below exclude genesis and getter transactions. This is an execution-equivalence test.

| Trace | PEVM workers | Commands | Business rejections | Successful cancels | Trades | Raw record |
|---|---:|---:|---:|---:|---:|---|
| Hand-calculated edge | 4 | 6 | 4 | 1 | 1 | [Edge](../results/parallel-evm/edge.json) |
| Balanced, seed 41 | 2 | 10,000 | 0 | 3,000 | 2,000 | [Balanced](../results/parallel-evm/balanced.json) |
| Cancellation-heavy, seed 41 | 2 | 10,000 | 0 | 6,000 | 500 | [Cancellation-heavy](../results/parallel-evm/cancel-heavy.json) |

The probe enters `execute_revm_parallel` directly with a specified worker count. The public block dispatcher can choose serial execution for small blocks. The checkout patch retains REVM return data on both execution paths and emits a diagnostic for an internal sequential fallback. The probe rejects that diagnostic. The sender has a single nonce sequence and the workload uses one book. PEVM commits each batch's storage changes before the next batch. Untimed getters inspect ordered IDs, balances, resting order state, consumed IDs and the priority counter. Getter transactions advance only the harness sender's nonce. The compiler, contract and runtime bytecode match the sequential comparison. [Upstream source](https://github.com/risechain/pevm/tree/e94b0e3df9c0c1b983ed3e4d78b3aefb0b5b7cc0) · [Solar build](evm-replay.md)

From the repository root, first produce `compiled.json` as documented for the EVM adapter. Set `compiled` to its path. Use a fresh temporary directory. The build pins PEVM's revision and lockfile. The original functional run used Rust 1.100.1 in debug mode and the native release binary. Both modes perform the same equivalence checks. The replay scope identifies the same source inputs as sequential adapter commit `805a241466913a04876f904e1af81112a1255a89` and native baseline `10f0676aef7ade54572cefff4443b9f21e08af7c`.

```bash
run_dir=$(mktemp -d)
experiments/parallel-evm/build.sh "$run_dir/pevm"
cargo build --release --locked -p clob-rs-bench
checker=experiments/parallel-evm/pevm_probe.py
pevm_bin="$run_dir/pevm/target/release/clob_probe"
native_bin=target/release/clob-rs-bench
python3 "$checker" "$pevm_bin" "$native_bin" "$compiled" crates/clob-rs-workload/tests/fixtures/edge-v1.json 4
for profile in native-smoke cancel-heavy; do
  gzip -dc "results/examples/$profile/trace-41.json.gz" > "$run_dir/$profile.json"
  python3 "$checker" "$pevm_bin" "$native_bin" "$compiled" "$run_dir/$profile.json" 2
done
```

## EIP-7928 on Amsterdam

Reth 2.11.0 built one private Amsterdam payload containing the exchange fixture's two funding calls, two initial placements and six measured-trace commands. The serialized block access list occupied 1,443 bytes. Two fresh Reth instances with separate databases each returned `VALID` for `engine_newPayloadV5`, adopted the same block, and exposed identical committed state and receipt roots. The four replay rejections, two successful commands and one fill are visible in the receipts. One receiver used default engine settings and one disabled BAL-parallel execution. Both validated a real BAL-bearing payload. This records builder and receiver compatibility under Amsterdam. It provides no BAL speedup estimate, networking measurement, proof-of-stake finality, or comparison with a fork that omits BALs. An E05/E06 run does not change the native scheduler.

The client archive is `reth-v2.11.0-x86_64-unknown-linux-gnu.tar.gz` from the upstream release. Its SHA-256 is `3b4dc68d56c0690801b91f5c5aabc6014b40ac4da2ed6d8ee6209a170f6a8e11`. The executable reports commit `b9abbcc1b982755baa9021e6874e2e58936ca65f`. The harness starts each node on loopback with peer discovery disabled and a disposable JWT. Transactions use synthetic genesis funding and the pinned Cancun-compiled Exchange runtime predeployed in the Amsterdam genesis. A fixed local-only signing identity makes the payload repeatable. Setup and command calls share this one block. [Reth release](https://github.com/paradigmxyz/reth/releases/tag/v2.11.0) · [Payload](../results/parallel-evm/amsterdam-payload.json) · [Builder and receiver observations](../results/parallel-evm/amsterdam.json)

```bash
python3 -m venv "$run_dir/py"
"$run_dir/py/bin/pip" install -r experiments/parallel-evm/bal-requirements.txt
"$run_dir/py/bin/python" experiments/parallel-evm/bal_probe.py /path/to/reth "$compiled" \
  crates/clob-rs-workload/tests/fixtures/edge-v1.json --save-payload "$run_dir/payload.json"
```

Two preliminary CLI commands failed before node startup. Reth names its genesis export `dump-genesis`; `dumpgenesis` exited with status 2. `--disable-discovery` conflicts with separate DNS-discovery and NAT options. The retained script uses the supported flags.
