# Monad's file ledger and a native exchange worker

This component connects the upstream executor used by monad-node to a separate process running the native exchange. It targets the pinned Category Labs code at `4d03eac` and uses monad-node-config's production `SignatureType`, `SignatureCollectionType` and Ethereum execution protocol. A deterministic offline driver issues ledger notifications. The four local fixture identities sign the round data, and three of them sign each non-genesis parent vote. The worker verifies the BLS aggregate, parent identity and actual round signature. The driver preselects the proposal sequence and emits its notifications. Consensus message exchange and finalization decisions belong to the full validator process.

Across five inputs, 112 canonical headers and five competing proposals passed the typed upstream validation and file-ledger path. The native state and ordered receipts matched all 4,765 admitted business commands. The driver performed 418 successful native result-file reads through the production state-reader trait. All five killed workers recovered to the same final state, receipt root and upstream branch identity. The 18-block seed-347 QUIC input contributed 144 commands and three closing anchors. Its roots can be compared directly to the independently verified QUIC event series. [Raw case records and executable identities](../results/iteration2/monad-ledger/observations.json) · [Build and scope](../results/iteration2/monad-ledger/build.json) · [Normalized QUIC comparison](../results/iteration2/monad-independent/overlap/cross-protocol-summary.json)

| Workload | Workload plus closing headers | Admitted commands | Successful native result reads |
|---|---:|---:|---:|
| Directed shared collateral | 10 | 13 | 34 |
| Matched QUIC input | 21 | 144 | 78 |
| Uniform four-book input | 27 | 1,536 | 102 |
| Hot four-book input | 27 | 1,536 | 102 |
| Shared-account four-book input | 27 | 1,536 | 102 |

## Where the worker attaches

The stock node's main function constructs its block policy, creates an execution-state thread client around a cached TrieDB reader, and installs MonadBlockFileLedger in its parent executor. The ledger persists a proposed block's RLP header and body and moves the proposed, voted and finalized links as notifications arrive. The worker opens that same FileBlockPersist format, traverses real upstream parent identifiers and verifies that each header identifies the decoded body. It checks EthBlockValidator, EthBlockPolicy and native-shaped delayed headers while replaying the branch. The ordinary proposed transaction contains the exact application bytes. The worker enforces the manifest, market domain and per-batch admission limits, executes the native MultiMarket, and stores its resulting execution header under the upstream block ID.

The included ResultReader implements the production ExecutionStateRead trait. It resolves a delayed commitment from the durable native result, checks its upstream ID and height, and confirms ancestry against the upstream finalized pointer when the policy asks for finalized state. It delegates envelope account and validator queries to its supplied backend. The driver supplies fixture-funded envelope accounts; the worker's CLOB balances, holds, order state and receipts come from the native application. A production integration can compose this reader around its chain's account and validator backend. [Stock node wiring](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-node/src/main.rs#L236-L279) · [File ledger callback handling](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-ledger/src/lib.rs#L266-L319) · [Upstream state reader](https://github.com/category-labs/monad-bft/blob/4d03eac861510cb0c09f80221e55b5ac430d09d0/monad-execution-state-read/src/lib.rs#L46-L76)

Each run includes a competing first-height proposal carrying the same business bytes and yielding the same native application ID. Distinct upstream consensus IDs produce distinct records. An unfinalized sibling cannot serve a finalized lookup. The writer publishes a complete flushed immutable result via a hard link, then synchronizes the directory. A separate subprocess starts again from the finalized file-ledger head and an empty cache. The driver also kills a worker with SIGKILL after it flushes a private temporary file, before the publication link, and retries using that same partial directory. This probes that publication boundary and orderly cold replay on the cloud filesystem. Power-loss recovery remains untested.

## Conditions for a live comparison

This driver uses the production signature and ledger types and its workers have separate operating-system lifetimes. A deployment still needs to supervise the worker as a continuous service, load chain-specific public validator keys and epochs, provide deterministic admission of general proposal bodies, install the native reader in each live process, configure independently funded envelope accounts and durable state sync, and verify actual voting, recovery and delayed finality across four validators. Current runtime reconstructs each branch from genesis to make provenance observable; a sustained deployment requires checkpoints and a bounded work queue. The stock execution-process startup in this environment was separately tested. This experiment reports file-ledger and execution correctness. [Policy and deployment investigation](iteration2-monad.md)

## Reproduction

Prepare a separate untouched checkout at the pinned upstream revision and initialize its matching execution submodule. Use the base policy and native CLI build instructions, Rust 1.97.1 and a writable local directory. Build the file-ledger worker with the command below. The pinned policy dependencies and worker sources are copied into a fresh upstream Cargo workspace.

```sh
python3 experiments/iteration2/monad-ledger/build.py "$MONAD_CHECKOUT"
python3 experiments/iteration2/monad-ledger/run.py \
  --worker "$CARGO_TARGET_DIR/debug/examples/clob_file_worker" --policy "$POLICY_TEST_BINARY" \
  --oracle "$NATIVE_ORACLE" --quic-inputs "$QUIC_INPUT_DIRECTORY" --out /tmp/clob-file-ledger-run
```

The output includes compressed header and body bytes, final head targets, the input manifest and full worker records. Reproduction should compare all five cases' checksums and semantic fields. Input and output paths are explicit and the run requires a new output directory.
