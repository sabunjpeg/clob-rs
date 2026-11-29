# Native application provider for four MonadBFT validators

Each validator loads the same manifest and owns its own local inbox, evaluator, journal and event stream. It checks an actual proposal's signed transaction body against the locally available bytes before admitting the protocol block ID. The application ID commits to the manifest, height, normalized parent, body digest and, from height three, the normalized ID, state root and ordered receipts root at height minus three. A distinct upstream branch can share an executed application level only when both its known parent and its exact frozen bytes yield the same normalized ID. Finalization follows the genuine callback's upstream ancestry. The provider exposes previously finalized results only for the corresponding protocol branch.

The per-validator worker owns a handle to the same compiled native CLOB library as the QUIC arm. It executes at most three admitted, unexecuted levels. Gated mode waits for current execution before policy admission returns. Overlap mode waits for the three-height anchor. This application does not create a consensus signature, vote or QC. Its vote event is emitted by the caller at actual dispatch, and an application fill is reported as verified only after a finalized carrying proposal covers its native result.

The journal stores admitted consensus and application identities, original command bytes, materialized roots and finalized branch changes, protected by framed lengths and SHA-256. Each update calls fdatasync. Reopening verifies the existing journal, reconstructs native state from the admitted bytes with the same evaluator, rejects a conflicting complete record, truncates an incomplete final frame and resumes bounded unexecuted work. The writer holds an exclusive lock per directory. Checkpointing is outside this short-history experiment.

The production Ethereum state-reader interface returns delayed headers with the normalized ID in extra data and the native state/receipt digests in their respective fields. A fixed funded Ethereum account carries one signed zero-value envelope per height. It has a synthetic fee credit independent of native CLOB balances. The four-node genesis roster is supplied by the consensus process. The experiment runs in a fixed membership epoch.

## Provider-only qualification

Build the standalone checker against the pinned evaluator shared library. It uses a private temporary node directory and the frozen seed-347 oracle. Its explicit test notifications exercise application boundaries separately from the four-validator consensus run.

```sh
export RUSTFLAGS="-L native=$CLOB_EVAL_DIR"
export LD_LIBRARY_PATH="$CLOB_EVAL_DIR${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
cargo +1.97.1 run --locked --manifest-path experiments/iteration3/monad-provider-check/Cargo.toml -- \
  results/iteration2/consensus/qualification/inputs /tmp/monad-provider-check parent
```

The directed run passed at six checked native state and ordered-receipt prefixes. After the first process stopped with one executed block and two durable pending admissions, the next process restored the native state, resumed both jobs, and reused those three admitted bodies after their inbox copies were removed. It rejected a conflicting finalized sibling, wrong signed bytes, a wrong delayed state root, concurrent journal ownership, and a checksum-damaged complete frame. It repaired a truncated final length prefix. The test also observed native-ready followed by the explicit host-ready callback on both process starts. The short test's notifications use synthetic protocol IDs. [Checks and native library identity](../results/iteration3/monad-provider/manifest.json) · [Gate outcomes](../results/iteration3/monad-provider/checks.json) · [Observed event stream](../results/iteration3/monad-provider/events.jsonl) · [Framed native journal](../results/iteration3/monad-provider/native.wal.gz)
