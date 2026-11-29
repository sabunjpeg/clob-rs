# Independent Monad file-ledger reproduction

A separate checkout of the frozen five-case driver created new ledgers, validated the stock signed header and body types, and replayed 4,765 CLOB commands. All five compressed archives and the complete observations document were byte-for-byte identical to the primary run, including upstream protocol IDs, cached application results, branch identifiers and final heads. Both collections used the same SHA-256 identified worker, policy and native CLI binaries on the same host. [Content hashes](manifest.json) · [Independent driver observations](observations.json) · [Original implementation and evidence](../../../docs/iteration2-monad-ledger.md)

The independent wire decoder checked the BLAKE3 filename of every persisted header and body, decoded and re-encoded its RLP, recovered the real synthetic EIP-1559 carrier signer, and checked nonce, calldata, manifest authorization, parent QC identity and round. It reconstructed each normalized application ID, including the D=3 parent ID, state and ordered receipt commitments carried in each header. It also checked the same-body sibling's distinct protocol ID and the three head pointers. The five cases contained 117 distinct header files, 112 body files and 102 headers carrying a delayed result. The cryptographic BLS signature and stateless envelope checks execute in the production-typed Rust fixture. The independent Python checker covers wire content and linkage. [Per-case wire observations](wire.json) · [Wire checker](../../../experiments/iteration2/monad-ledger-independent/wire.py)

| Input | Persisted result records at SIGKILL | Records after restart | Records identical to a cold replay and the primary archive |
| --- | ---: | ---: | ---: |
| Shared B/C protocol fixture, seed 347 | 7 | 21 | 21 |
| Four-book uniform trace, seed 41 | 9 | 27 | 27 |

The independent harness restored immutable upstream header/body bytes and finalized-head pointers into temporary directories. It started a real worker process, observed a strict ordered prefix of published files, sent SIGKILL and confirmed process exit by that signal. It then restarted on the same partially populated cache and ran another worker on an empty cache. Previously published files retained their contents, and all three results agreed byte-for-byte. This tests process interruption on the recorded filesystem and an already available finalized history. The fixture issued its ledger notifications locally. Live consensus recovery, sudden host power loss and timing under load remain unmeasured. [Record hashes after restart](interrupted.json) · [Independent interruption driver](../../../experiments/iteration2/monad-ledger-independent/interrupt.py)

## Reproduction

Run the primary `run.py` on a fresh output directory to reproduce the complete driver including its production API validation. For the two additional independent checks, install the pinned Python BAL dependencies in a virtual environment and add `blake3==1.0.8`. Set `archives` to the directory produced by the file-ledger driver and `worker` to its built executable. Each output path must be unused.

```sh
python experiments/iteration2/monad-ledger-independent/wire.py \
  "$archives"/*.json.gz --out /tmp/monad-wire.json
python experiments/iteration2/monad-ledger-independent/interrupt.py "$worker" \
  "$archives/quic-347.json.gz" "$archives/uniform-41.json.gz" --out /tmp/monad-interrupted.json
```

Process scheduling can change the exact number of files published when the signal takes effect. The acceptance conditions require a nonempty strict prefix, actual SIGKILL termination and exact full replay agreement.
