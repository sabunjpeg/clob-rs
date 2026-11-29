# Native sequential execution in the validator

The validator process owns one evaluator and executes declared bodies in order. The application uses the existing v2 shared ledger, global order IDs and per-book price/time priority. The exported ABI works across the research application's Rust toolchain and the consensus client's older compiler.

Build the library at the repository root. On Linux the runtime loader must be able to locate `libclob_pipeline_eval.so` in the build's release directory.

```sh
cargo build --release --locked -j1 --manifest-path experiments/consensus/native-evaluator/Cargo.toml
python3 -B experiments/consensus/native-evaluator/check.py \
  experiments/consensus/native-evaluator/target/release/libclob_pipeline_eval.so \
  /tmp/new-evaluator-verification.json
```

The C header specifies caller pointer and buffer ownership. Creating a handle validates and executes the manifest genesis. It returns raw 32-byte SHA-256 roots over the compact native snapshot and the empty receipt array. Body admission checks JSON types, fields, indices and envelope limits. Each successful block call additionally verifies the corresponding exact payload digest from the manifest, applies stable cancellation-first ordering to the batch, verifies the complete native state, and returns both roots and the number of trade fills. Absolute receipt positions continue across blocks. Business rule rejections produce ordinary receipts within the batch.

A shape, count, position or digest error returns before any application state or output mutation. An internal invariant failure terminates the process. After the declared heights, a maximum of twelve literal `[]` heartbeats can advance the state. Each returns the current state root, the empty receipt root and zero fills. The consensus adapter owns votes, certified ancestry, reconstruction and observation of validated commitment.
