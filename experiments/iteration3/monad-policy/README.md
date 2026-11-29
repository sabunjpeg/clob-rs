# Ethereum transaction carrier for the Monad consensus experiment

One EIP-1559 transaction carries the exact canonical CLOB batch. The proposer signs with the pinned upstream S1 test identity and uses nonce `height - 1`, devnet chain ID 1337, destination `0x42` repeated twenty times, zero value and priority fee, and a maximum fee of one trillion wei. Gas is the larger of two million and `21,000 + 40 × calldata length`, bounded by the upstream per-transaction cap. Each node receives the same static development roster and synthetic carrier account view. The production Ethereum transaction validator, block policy and consensus state machine operate on those inputs. The CLOB provider supplies the native execution state and the branch-specific result from three heights earlier.

The directed test drives the actual proposal, validator and policy entry points through four successive heights. At H1 it checks missing and incorrect ingress bytes, a different signer, a properly signed alternative body, a premature result and an idempotent admission. Its 102,401-byte emitted body covers 1,024 placements including repeated order IDs. The signed H1 envelope requires 4,117,040 gas. The test checks external transaction-hash vectors for that batch and the three empty successors. At H4 it varies the normalized H1 ID, state root and receipts root separately. All three fail the stock coherence check before the native provider will accept a vote-dispatch notification for the candidate. This test uses locally generated 3-of-4 certificates. The network comparison uses the separately qualified 32-command workload and excludes this large envelope.

After staging the integrated sources and exporting the evaluator library paths as in the [executor instructions](../monad-consensus/README.md), run this command in the pinned upstream checkout.

```sh
CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 cargo +1.97.1 test --locked --offline -j1 \
  -p clob-monad-harness --bin clob-monad stock_validation_binds_the_signed_heavy_body_before_coherency -- --nocapture
```

The four-process seed-347 qualification also supplies an external check on these carrier fields. Python signs each batch independently, rebuilds the one-transaction Ethereum trie root, reads each finalized block from the individual validator's ledger and compares all H−3 fields with the retained application oracle. Across four nodes this covered 88 finalized carriers and 80 delayed commitments, including 18 filled heights per node. The checker also compares each committed protocol ID and parent across the four validator ledgers. The consensus-level cryptographic audit covers certificates and finality separately. [Test results and artifact identities](../../../results/iteration3/monad-policy)

From the research checkout, run with `eth-account==0.13.7` and `rlp==5.0.0`. Supply the original upstream checkout, input files (including the native oracle), and the extracted four-node certificate directory.

```sh
python -B experiments/iteration3/monad-policy/check_carriers.py "$MONAD_UPSTREAM" "$QUALIFIER_INPUTS" "$CERTIFICATES"
```
