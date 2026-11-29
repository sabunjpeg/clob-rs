# RQ3B native Monad policy and deployment evidence

The pinned MonadBFT stateless block validator and branch-aware block policy accepted native CLOB commitments at its production three-block delay. On the same 18 released batches as pipeline B, the C component reproduced every normalized block ID, ordered receipt root and economic state root from genesis through the three drain heights. All four B validators recorded matching executed and verified results for all 18 command heights in both debug and release qualifications. The cross-check includes the signed normalized ID of the carrying H+3 header. This verifies common application evidence across two real code paths. Distributed C ordering, verified-finality latency, interruption recovery and sustainable throughput remain unmeasured. [B release comparison](../results/iteration2/monad-policy/b-release-overlap.json) · [B debug comparison](../results/iteration2/monad-policy/b-debug-overlap.json) · [Scope of the earlier consensus experiments](consensus-feasibility.md)

## Production interfaces exercised

The upstreams were `category-labs/monad-bft@4d03eac861510cb0c09f80221e55b5ac430d09d0` and its recorded execution submodule `category-labs/monad@833104bca023e02e7fa6fce0a47626c5b91c3372`. A package integration test sends one genuinely signed EIP-1559 carrier per block. Its calldata is the exact compact v2 batch. It uses the existing mock dev-chain configuration, test consensus signing types, a synthetic carrier-account balance/nonce reader, and in-memory branch-keyed native results. The stock stateless validator revalidates the assembled proposal and its transaction metadata. The sequential CLOB state machine reads the carrier body, applies stable cancellation-first ordering and computes SHA-256 over the canonical complete multi-book state and each block's ordered receipts. Genesis requires accepted placements. The test-only result header carries the normalized application ID in its `extra_data`, plus the two economic roots. Proposed Ethereum-input header extra data remains subject to the upstream zero-field rule. The surrounding application adapter supplies this native result namespace in place of the ordinary Ethereum execution output. [Component](../experiments/consensus/monad-policy/native_clob.rs) · [Stateless validation](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-eth-block-validator/src/lib.rs#L104)

The real proposer path asks `get_expected_execution_results` for its canonical ancestor; `check_coherency` compares the whole proposed result header against a fresh lookup. H1 and H2 carry no result, H3 carries genesis, and H4 onward carry H−3. Uncommitted results are looked up by actual protocol block ID and height. After an explicit upstream commit notification the lookup switches to the committed cache and sets the finalized flag. In the stock node, the block tree invokes coherency before the consensus state can vote. A separate QC rule checks that a QC refers to the actual voted header and whether the voted round follows its parent QC in the immediately preceding round, returning the parent as committable. Elapsed blocks or successful policy calls alone cannot establish that a result is final. [Node delay](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-node/src/main.rs#L115) · [Delayed result and commit cache](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-eth-block-policy/src/lib.rs#L1271) · [Coherency](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-blocktree/src/blocktree.rs#L276) · [Vote gate](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-consensus-state/src/lib.rs#L1677) · [Commit rule](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-consensus-types/src/quorum_certificate.rs#L99)

| Independent of the B network fixture | Commands | Valid C headers including drains | Unavailable ancestor | Wrong result field |
| --- | ---: | ---: | ---: | ---: |
| Shared-collateral directed trace | 13 | 10 | 8 | 24 |
| Four-book uniform, seed 41 | 1,536 | 27 | 25 | 75 |
| Four-book hot book, seed 41 | 1,536 | 27 | 25 | 75 |
| Four-book shared collateral, seed 41 | 1,536 | 27 | 25 | 75 |

Each missing ancestor and each single-field change to state root, receipt root or normalized ID failed coherency; those candidates passed the same stateless envelope validation. Each run also denied an unavailable same-height sibling and exercised actual committed-cache lookup. All 79 non-drain batch states were replayed from genesis via the separately built v2 CLI, and all 91 block receipt digests, ordered positions, final states and full-history receipt digests matched. The B input added 144 commands and 21 headers using SHA-256 manifest `2c439ace6495d950ef0259d1855112ef773a78312a09b2497907ea17f5360586`. The fixture admits a fixed body at each height. These tests supply no general fork rollback, authenticated-peer, durable voting, network execution or finality measurement for C. The upstream `monad-testground` alternative uses a mock execution protocol, passthrough policy and mock ledger. [Complete per-height observations](../results/iteration2/monad-policy/validated.jsonl) · [Manifest and binaries](../results/iteration2/monad-policy/manifest.json) · [Upstream testground wiring](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-testground/src/executor.rs)

## Reproduce the C component

From this repository on x86-64 Linux with Rustup, Python 3 and the Rust workspace's native build prerequisites, use an unused directory and the specified git revisions. The Rust-only policy package requires the top-level execution submodule for workspace dependency metadata. The preparer verifies both revisions, adds the dev-only test dependencies and applies the checked minimal lockfile update to use this project's pinned serde_json. The tested host used an existing Cargo dependency cache and one compilation job.

```sh
repo=$(pwd)
scratch=$(mktemp -d)
up="$scratch/monad-bft"
git clone --filter=blob:none https://github.com/category-labs/monad-bft "$up"
git -C "$up" checkout --detach 4d03eac861510cb0c09f80221e55b5ac430d09d0
git -C "$up" submodule update --init --depth 1 monad-execution
python3 experiments/consensus/monad-policy/prepare.py "$up"
cargo +1.100.1 build --release --locked --manifest-path experiments/scheduling/Cargo.toml
oracle="$repo/experiments/scheduling/target/release/clob-schedule"
(
  cd "$up"
  CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 cargo test --locked -j1 \
    -p monad-eth-block-policy --test native_clob --no-run --message-format=json
) > "$scratch/build.jsonl"
policy=$(python3 -c 'import json,sys; print(next(v["executable"] for v in map(json.loads, open(sys.argv[1])) if v.get("executable") and v["target"]["name"]=="native_clob"))' "$scratch/build.jsonl")
python3 experiments/consensus/monad-policy/verify.py --policy "$policy" --oracle "$oracle" --out "$scratch/policy.jsonl"
cmp "$scratch/policy.jsonl" results/iteration2/monad-policy/validated.jsonl
b=results/iteration2/consensus/qualification
python3 experiments/consensus/monad-policy/compare_b.py --policy "$policy" --oracle "$oracle" \
  --inputs "$b/inputs" --events "$b/release-overlap" --out "$scratch/B-C.json"
```

The upstream test binary also executes a Rust `should_panic` regression for an otherwise legal cancellation in genesis. Its expected panic can appear on stderr. The final test status and emitted per-height observations determine success.

## What the cloud could run

An ordinary two-entry `io_uring_setup` returned `EPERM` on the host and in an unprivileged, network-disabled container. The upstream single-node smoke recipe supports a regular 4 GB sparse file, so we also ran its stock `monad-mpt` database initializer against a fresh file. The actual binary exited 139 at `Ring::Ring`, printing `io_uring_queue_init_params failed: Operation not permitted (1)`. The official prebuilt image used here has immutable Linux-amd64 manifest `sha256:6911fe96d2c1caff177c6b6086103d044232118f2a27c48d62387b794db1e529`. Its `monad-node --version` identifies a different, modified revision `26553fb…`. This is a stock environment diagnostic. The tested source pin's on-disk DB also constructs a ring and asserts that creation succeeds; disabling kernel polling still requires ring creation. [Stock process output](../results/iteration2/monad-policy/stock-mpt.log) · [Binary identity](../results/iteration2/monad-policy/stock-node-version.log) · [Pinned ring implementation](https://github.com/category-labs/monad/blob/833104bca023e02e7fa6fce0a47626c5b91c3372/category/core/io/ring.cpp#L28) · [Pinned database configuration](https://github.com/category-labs/monad/blob/833104bca023e02e7fa6fce0a47626c5b91c3372/cmd/monad/main.cpp#L333)

```sh
python3 experiments/consensus/monad-policy/host.py
scratch=$(mktemp -d)
cc -static experiments/consensus/monad-policy/ring.c -o "$scratch/ring"
docker run --rm --network none -v "$scratch/ring:/ring:ro" \
  ubuntu@sha256:d66b366dac61b575bee2aef07e9c26e8070096fbe84a3d4d3eb0da069b5d76db /ring
truncate -s 4GB "$scratch/test.db"
image_ref=categoryxyz/monad@sha256:6911fe96d2c1caff177c6b6086103d044232118f2a27c48d62387b794db1e529
docker run --rm --network none -v "$scratch:/triedb" --entrypoint monad-mpt "$image_ref" \
  --storage /triedb/test.db --create --root-offsets-chunk-count=2
```

The C++ execution program offers an in-memory database mode. The packaged consensus node opens TrieDB through its own configured path, while execution consumes the node's ledger. In-memory execution alone cannot demonstrate durable cross-process roots, crash recovery or full C finality. The development host had four CPU-equivalents, a 16 GiB memory limit, about 42.5 GiB workspace space at the host probe, no visible NVMe or hugetlbfs, and zero allocated large pages. Kernel settings were read-only; the UDP default and maximum buffers were 212,992 and 4,194,304 bytes. [Host observation](../results/iteration2/monad-policy/host.json) · [Earlier node builds and their failures](consensus-feasibility.md)

## Infrastructure and acceptance for a genuine B/C run

For a development smoke host, the pinned upstream Docker source recipe lists x86-64-v3/AVX2, four or more physical cores and at least 60 GB free for images and build cache. It runs `cd docker/single-node && nets/run.sh` against a fresh regular sparse database, first creating TrieDB and genesis. Use the exact source/submodule revisions above with recursive submodules, the supported GCC 15 or Clang 19 toolchain, libstdc++, CMake 3.30 or newer and the upstream native dependency installers. The source Docker recipe and packaged services require host capabilities beyond ordinary unprivileged containers. For the packaged layout, provision `/dev/triedb`, persistent consensus ledger/WAL and a shared state-sync IPC path, working io_uring, the socket buffers set to 62,500,000 bytes and the configured huge-page pool. The packaged setup requests four 1 GiB and 2,048 2 MiB huge pages on NUMA node 0. [Smoke setup](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/README.md#using-docker) · [Pinned smoke compose](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/docker/single-node/nets/compose.yaml) · [Compiler and dependency instructions](https://github.com/category-labs/monad/blob/833104bca023e02e7fa6fce0a47626c5b91c3372/README.md#minimum-development-tool-requirements) · [Pinned packaged services](https://github.com/category-labs/monad-bft/tree/4d03eac861510cb0c09f80221e55b5ac430d09d0/debian/usr/lib/systemd/system)

The official validator operator specification calls for bare metal with a 16-core CPU at 4.5 GHz or faster base clock, at least 32 GB RAM, separate 2 TB TrieDB and 500 GB OS/MonadBFT PCIe Gen4×4 NVMe devices, and 300 Mbit/s per validator. Cloud environments are outside official operator support. No infrastructure was provisioned. [Official operator hardware requirements](https://docs.monad.xyz/node-ops/hardware-requirements)

1. On four equally resourced validators, build the pinned C++ execution and Rust consensus services. Keep each node's independently generated secp/BLS identities, peer list, genesis, validator set and forkpoint consistent with its own isolated devnet. The packaged services document the exact flags and paths for starting the execution genesis initializer, persistent execution and `monad-node`. Archive configuration and executable hashes. Confirm that a stock four-validator network actually orders and durably executes ordinary blocks before changing the application. [Node startup arguments](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-node/README.md) · [Execution service](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/debian/usr/lib/systemd/system/monad-execution.service)
2. Install a versioned native application provider on each C validator. It must durably bind the exact admitted body, normalized application ID, native roots and actual consensus branch ID, restore by replay, and supply the ancestor-specific result to the production block policy. Reserve the application namespace and enforce its fixed-body admission rule at each validator. The component test supplies the tested types and lookup boundary. A stock Ethereum execution service with an unmodified account reader cannot directly supply this CLOB header.
3. Reproduce the common qualification manifest and both applications' cryptographically supported ordering and execution-finality conditions. Each result requires H finalized on its canonical protocol branch and a finalized carrying header H+3 that contains the verified normalized ID, state and ordered receipt commitment for H. Observe unavailable bodies, bounded queues, withholding, recovery and interrupted validators with retained bodies, WALs and certificates. Admit a timing panel only after independent offline proof checks agree with each live replica.
4. Match core allocations, storage class, deployed bodies, open-loop release deadlines, topology and network conditions on the same hosts for B and C. Archive per-node ordering, execution completion and full result verification, including censored fills, arrival skew and backlog. An unmatched C load test cannot estimate a B/C speedup.
