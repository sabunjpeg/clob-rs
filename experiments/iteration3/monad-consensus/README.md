# Four-process native Monad consensus executor

This executable hosts `monad_state::MonadState` from `category-labs/monad-bft` at `4d03eac861510cb0c09f80221e55b5ac430d09d0`, with the pinned execution submodule `833104bca023e02e7fa6fce0a47626c5b91c3372`. The upstream state machine signs proposals, votes and timeouts, authenticates messages arriving from actual loopback UDP endpoints, verifies certificates, chooses leaders with its weighted round robin and issues the finalized ledger commands. Each of four operating-system processes owns one private secp256k1 key, one BLS key, an application worker, an event WAL and a ledger. The roster gives all four the same stake.

The replacement services are a static devnet chain configuration, loopback UDP router, single-thread event executor, local wall clock and timers, the native CLOB transaction supplier and execution provider, and local file history. The upstream Ethereum block validator and block policy handle the signed EIP-1559 CLOB carrier and delayed Ethereum header. The experiment specifies one eligible application batch per height. Distinct upstream proposal IDs and rounds can nevertheless carry the same native input. Every release is checked against the validator's local inbox. There are no full nodes or stake changes in this finite testnet. State synchronization from an external execution snapshot fails explicitly. Normal process restart is supported by the event journal plus the local native state journal and peer block synchronization.

## Reproduction

Install the pinned Rust toolchain in the upstream checkout. Initialize its execution submodule. From the research integration checkout, stage the host package in a fresh upstream checkout.

```sh
python3 -B experiments/iteration3/monad-consensus/stage.py /tmp/monad-pinned
cargo build --manifest-path experiments/consensus/native-evaluator/Cargo.toml --locked --release -j1
export LIBRARY_PATH="$(realpath experiments/consensus/native-evaluator/target/release)"
export LD_LIBRARY_PATH="$LIBRARY_PATH"
cd /tmp/monad-pinned
cargo +1.97.1 build --offline --locked --release -j2 -p clob-monad-harness
```

Staging applies the frozen harness-only addition to the upstream Cargo lock. Record the exact dynamic library and binary hashes. Set `CARGO_TARGET_DIR` to reuse a dependency cache. The cloud qualification and optimized run records state the actual profile and flags. When dependencies are not cached, provision the packages in the upstream lock before using the offline build command.

The external controller allocates four endpoints and writes `peers.json`, an array of four IPv4-loopback address/port strings. Run `clob-monad keygen CLUSTER` once. The command creates `roster.json` and four local seed files under `nodeN/identity`. The public-keys document is index ordered. Each node validates its own keys against its listed member. Each native application requires its own manifest and `inbox/`, under `nodeN/app/`. Start each actor with `clob-monad run CLUSTER INDEX`. Set `CLOB_MONAD_DELTA_MS` to the experimental pacemaker parameter (default 50 ms). The executor uses a real-time timestamp update every ten milliseconds and upstream-generated vote and pacemaker timers.

## Four-process qualification

The exact original release command uses the shared controller from the comparison worktree. On an integrated checkout the local controller is selected by default. Before integration, use the controller checkout containing `experiments/iteration3/comparison/cluster_c.py` (tested revision `46d1196`). The 18-height input is committed under `results/iteration2/consensus/qualification/inputs`. Provide a fresh output path.

```sh
python3 -B experiments/iteration3/monad-consensus/qualify.py /tmp/monad-pinned/target/release/clob-monad \
  "$LIBRARY_PATH/libclob_pipeline_eval.so" results/iteration2/consensus/qualification/inputs /tmp/monad-qualification \
  --controller /tmp/clob-controller/experiments/iteration3/comparison/cluster_c.py
```

## Evidence boundaries

Retain `roster.json`, per-node `protocol.jsonl`, `wal.bin`, `wire/`, `ledger/{headers,bodies,finalized}/`, `app/events.jsonl` and the application WAL. The `identity` files are private. The durable event WAL binds its node index, exact roster document and exact manifest. The WAL stores the untrusted inbound Monad event before invoking the state machine, preserving actual votes, timeout messages, proposal inputs and timestamp updates. Live safety-sensitive outbound messages also require their same-round fence before dispatch. The executor suppresses all outgoing network traffic until replay finishes. Any inconsistent replay of an existing finality file terminates startup. The public protocol file records the source WAL event for each signed outbound message. Outbound RLP is recorded under its SHA-256 digest. Upstream protocol IDs are distinct from the normalized application IDs.

The durable marker `ledger/finalized/H.json` identifies the actual finalized Monad header, body, source WAL input, and block round. The marker timestamp was sampled before its file and directory were synchronized. The local application `ordered` event is emitted after the durable finality marker returns. The application verifies a filled height after the actual ordering of its delayed anchor. Independent proof checking uses the authentic incoming/sent protocol packets, weighted signers, finalized header bytes and the validator-specific WAL prefix. Wall-clock latency still depends on the locally trusted timestamp and observer instrumentation. The manual normal restart and measured interruption protocols have separate output archives.
