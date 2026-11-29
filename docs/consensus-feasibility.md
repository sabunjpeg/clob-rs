# Consensus and replicated execution feasibility

## What ran

The C01/C02 probes support the integration decision for [RQ3A](https://github.com/sabunjpeg/clob-rs/issues/5) and [RQ3B](https://github.com/sabunjpeg/clob-rs/issues/6). These are functional development runs on one Linux host. No latency or capacity was collected.

| Candidate and check | Observation | What the observation measures |
| --- | --- | --- |
| `edgedlt/hotstuff2`, native four-validator happy path | Four nodes agreed on 54 block hashes. The fixture reported 223 network messages. | Real library, Ed25519 voting, in-process channels, mock timer and test executor. |
| `dshulyak/hotstuff2`, unchanged example | Four QUIC processes agreed through height 5, three continued through 11 while node 3 was down, and all four agreed through 16 after restarting node 3 against its existing database. | Common committed prefix and ordinary crash recovery in this pipelined prototype. Heights are checkpoint thresholds. |
| Same Rust example with one proposer input supplied | All four databases recorded the balanced v1 trace digest as the committed block ID at height 2. Four fresh post-commit native processes each reproduced 10,000 receipts, 7,000 placements, 3,000 successful cancels and 2,000 fills. All matched the archived state and receipt hashes. | Content-bound replay by observers after ordering. Neither the votes nor the block ID certified an execution result. |

The recovery check used one temporary key per node, BLS-signed consensus messages, separate SQLite files and loopback QUIC endpoints. It killed process 3, read the maximum persistent commit height **after** the process exited, required five additional common blocks on the other three, then restarted it and required five more on all four. Each comparison checked the contiguous parent links from genesis through the selected height and SHA-256 of that whole prefix. The halted process's leadership at termination was uncontrolled. This run does not establish leader-specific recovery latency, WAN performance, or Byzantine safety.

The first probe tested the author's `TestIntegration_FourNodesHappyPath` verbatim. Its Go client documents a consecutive-view parent-commit rule and a quorum of new-view messages. The authors of the paper describe a conditional synchrony wait when the preceding view lacks a suitable certificate. A release calling itself “HotStuff-2” and a green happy-path test establish too little to transfer the paper's fault guarantees. The `relab/hotstuff` factory at `3179c6e` lists other rule sets. The Rust client implements its own explicit pipelined variant. Its design notes document timing assumptions. Neither prototype is a certified reference implementation for a matched RQ3B comparison. [HotStuff-2 authors' protocol explanation](https://decentralizedthoughts.github.io/2023-04-01-hotstuff-2/) · [Go proposal and commit rules](https://github.com/edgedlt/hotstuff2/blob/3befaaf5238063e03a22cb0719b64cb929289383/hotstuff2.go) · [Go alternative rules](https://github.com/relab/hotstuff/tree/3179c6e62929294961acbfd9bf8445769716a121/protocol/rules) · [Rust variant notes](https://github.com/dshulyak/hotstuff2/blob/9c0694bae302c062609e425436fad4cf710b7fd7/NOTES.md)

## Application integration gate

The Rust prototype accepts an opaque ID at `Proposer::propose`. Its example normally chooses a random ID. The small driver instrumentation supplies the 32-byte SHA-256 of the archived uncompressed canonical trace for node 0's first proposal and retains the upstream behavior thereafter. Signed blocks include the ID. The observer verifies the committed ID before reading a local copy of the exact input bytes and executing `clob-rs-bench --replay`. All four observer runs used the same one-market engine revision `10f0676`. This establishes identity and independent replay in a diagnostic with pre-distributed inputs. It omits command propagation and replicated execution inside the voting process. [Example driver](https://github.com/dshulyak/hotstuff2/blob/9c0694bae302c062609e425436fad4cf710b7fd7/example/src/protocol.rs) · [Pipelined proposal handling](https://github.com/dshulyak/hotstuff2/blob/9c0694bae302c062609e425436fad4cf710b7fd7/src/pipelined.rs) · [Archived expected digests](../results/examples/native-smoke/run.json)

C03 requires a canonical payload binding the parent, height, application schema, ordered command bytes and the specified predecessor execution result. Validators must independently recover the bytes, apply the versioned application state machine, and check the domain-separated state and ordered receipt commitment for the specified height. Persistence must atomically associate that result with the correct committed application parent and support replay after restart. The gated mode needs validated current results before authorizing dependent progress. The overlapping mode needs an agreed maximum commitment lag, a bounded queue, backpressure, and recovery of both committed and pending work. A fill qualifies for the proposed full-finality metric only when the agreed commitment covering that execution is itself finalized and verified. Recording an ordering certificate and a successful local replay is insufficient for that measurement.

The Rust example's `on_propose` validates the signed proposal and chain certificates without passing per-height CLOB state or receipts through an application validity callback. Its sync path also needs equivalent application validation. The Go client provides pre-vote `Executor.Verify`, but `checkCommit` updates consensus state before calling `Executor.Execute`, and the result hash does not feed into its commit callback. Adding a native validity rule to either requires a protocol integration decision with consequences for finality. For C03–C07 the open decisions are the actual supported client and version, which bytes/roots validators must check before voting, and which prior height an overlapping commitment covers. These choices need review against the v2 engine and crash recovery before either mode can be timed. [Go executor call sites](https://github.com/edgedlt/hotstuff2/blob/3befaaf5238063e03a22cb0719b64cb929289383/hotstuff2.go#L568-L589) · [Rust transport and synchronization](https://github.com/dshulyak/hotstuff2/blob/9c0694bae302c062609e425436fad4cf710b7fd7/example/src/protocol.rs)

## Reproduce the HotStuff probes

Use fresh directories and empty output paths. The cluster script deletes only its private temporary keys, node databases and scratch files when it exits. Its JSON records the expected source revision, binary digest, launch arguments, per-replica prefix hashes, endpoints, public-key file digest and observed outcomes. In the original two reports the field `upstream_revision` declares the expected SHA. The runner identifies the executable by hashing its bytes and cannot infer its build revision from that digest. The retained builds were made from the separately checked-out commits. The provenance manifest links observed checkout SHAs and lockfiles to the measured binaries, including the sole modified driver for the observer run. [Build identities](../results/consensus/2026-11-29/provenance.json)

New runs use new keys, random block IDs and ports, so compare the per-run agreement predicates. Use `results/consensus/2026-11-29` for the retained observations. The test machine ran Debian 13 x86-64, Linux 6.18.57, AMD EPYC 9V74, four CPUs of cgroup quota and 16 GiB of memory. Builds and functional checks shared the host. No benchmark used their elapsed times.

```bash
# From the clob-rs checkout
project=$(pwd)
probe=$(mktemp -d)
git clone https://github.com/edgedlt/hotstuff2.git "$probe/edgedlt"
git -C "$probe/edgedlt" checkout --detach 3befaaf5238063e03a22cb0719b64cb929289383
(cd "$probe/edgedlt" && GOMAXPROCS=1 go test -p=1 -count=1 -v -run '^TestIntegration_FourNodesHappyPath$' .)
# Tested with Go 1.24.10, as pinned by upstream go.mod.
git clone https://github.com/dshulyak/hotstuff2.git "$probe/rust-quic"
git -C "$probe/rust-quic" checkout --detach 9c0694bae302c062609e425436fad4cf710b7fd7
rustup toolchain install 1.79.0 --profile minimal
(cd "$probe/rust-quic" && cargo +1.79.0 build --locked -j1 -p example)
python3 experiments/consensus/cluster.py "$probe/rust-quic/target/debug/example" "$probe/stock.json"
# The pinned upstream lock includes time 0.3.31. Rust 1.100.1 fails during type inference. Rust 1.79.0 builds the original lock.
python3 experiments/consensus/trace-proposal.py "$probe/rust-quic"
(cd "$probe/rust-quic" && cargo +1.79.0 build --locked -j1 -p example)
git clone --no-checkout "$project" "$probe/native"
git -C "$probe/native" checkout --detach 10f0676aef7ade54572cefff4443b9f21e08af7c
(cd "$probe/native" && cargo build --locked -j1 -p clob-rs-bench)
python3 experiments/consensus/cluster.py "$probe/rust-quic/target/debug/example" "$probe/observer.json" --observer "$probe/native/target/debug/clob-rs-bench"
```

![Persisted commit heights by replica across the stock recovery experiment](../results/consensus/2026-11-29/checkpoints.svg)

Each point shows a replica's database tip when the harness observed that phase. Dashed lines show the full prefix that was checked across the active replicas. Node 3 was offline during the middle phase. Phase spacing is categorical. Rebuild this figure with `python3 experiments/consensus/plot-checkpoints.py results/consensus/2026-11-29/quic-stock.json checkpoints.svg` (Matplotlib 3.10.8).

## MonadBFT feasibility

The official Category Labs consensus revision `4d03eac` references execution submodule `833104b`. Its `test_voted_commit_requires_qc` passed, exercising the distinction between a proposal and observing a QC. `test_ledger_propose_and_commit` also passed. It constructs two state-machine contexts with an in-memory Ethereum backend and an execution delay of four, then checks coherent ledger progress. These are upstream consensus-state checks with test inputs and the fixture’s `NopSignature`. Neither is a four-validator deployment. They establish separate observation points for proposed, voted and finalized outcomes and a concrete execution-coherence gate. [QC test and distinction](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-consensus-state/src/lib.rs#L3544-L3637) · [Ledger fixture](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-consensus-state/src/lib.rs#L5684) · [Finalized callback](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-consensus-state/src/lib.rs#L1442-L1493)

The upstream `raptorcast_smoke_four_nodes` test also passed. It ran four instances of the state machine to epoch 4, used a 20-entry epoch, and enforced at least 60 entries in each mock ledger. The verifier compared every shorter committed ledger with the longest prefix and allowed up to five entries of skew. The test uses an in-process Raptorcast router, simulated delivery, `NopSignature`, a pass-through block policy and `MockExecutionProtocol`. This checks a functional consensus-state fixture. A full-process network with cryptographic votes and native CLOB validity remains untested. [Test parameters](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-mock-swarm/tests/raptorcast.rs#L49-L101) · [Fixture types](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-mock-swarm/src/raptorcast.rs#L521-L534) · [Raw result](../results/consensus/2026-11-29/monad-four.log)

The full `monad-node` target failed to build on the default toolchain environment because bindgen could not locate `stddef.h`. The upstream-documented `gcc-15` configuration failed because that compiler is absent. This machine also had no reserved huge pages, and the documented host huge-page and UDP-buffer settings were read-only for the task user. The bundled Compose config is privileged and launches an Ethereum execution client. Even a successful stock launch on a suitable host would still need a reviewed native CLOB application policy, result format and state reader to run a matched C07 comparison. No MonadBFT validator network or RQ3B finality comparison was measured. [Node prerequisites](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/README.md) · [Documented native build](https://github.com/category-labs/monad-bft/tree/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-node) · [Recorded host capabilities](../results/consensus/2026-11-29/monad-host.json)

```bash
# Run from clob-rs. Use a fresh temporary directory.
probe=$(mktemp -d)
python3 experiments/consensus/monad-host.py > "$probe/host.json"
git clone https://github.com/category-labs/monad-bft.git "$probe/monad-bft"
cd "$probe/monad-bft"
git checkout --detach 4d03eac861510cb0c09f80221e55b5ac430d09d0
git submodule update --init --depth 1 monad-execution
git -C monad-execution rev-parse HEAD
rustc --version  # pinned 1.97.1
cargo test --locked -j1 -p monad-consensus-state --lib test_ledger_propose_and_commit
cargo test --locked -j1 -p monad-consensus-state --lib test_voted_commit_requires_qc
cargo test --locked -j1 -p monad-mock-swarm --features raptorcast --test raptorcast raptorcast_smoke_four_nodes
# The following are the two failed native build attempts, distinct from the tests.
cargo build --locked -j1 -p monad-node
CC=/usr/bin/gcc-15 CXX=/usr/bin/g++-15 TRIEDB_TARGET=triedb_driver \
  ASMFLAGS=-march=haswell CFLAGS=-march=haswell CXXFLAGS=-march=haswell \
  cargo build --locked -j1 -p monad-node
```

The recorded logs contain the test runner output and the raw error sections from both builds. A supported full native setup additionally needs the recursive execution submodules, upstream's native build dependencies and a host compatible with its kernel requirements. The observed build failures are environment-specific. A genuine comparison needs the same native application protocol and equivalent full execution finality at both clients. The remaining C08 and C09 throughput, fill-latency and leader recovery panels are unmeasured.
