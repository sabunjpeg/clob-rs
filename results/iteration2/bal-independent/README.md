# Independent BAL collection and review

A clean checkout at `bbf0bf36bda31136ecdc148dd7cf7efcbe5767b8` executed the full matrix with order seed 8862. The primary used 7928. Both ran on the same four affinitized CPUs with an exclusive research slot. Both used the same four SHA-256-identified executables/artifacts and Python environment. The repeat covers fresh processes, fresh data directories and an independent execution order. A separate compiler or machine replication remains untested. [Protocol](../../../docs/iteration2-bal-protocol.md) · [Independent raw measurements and payloads](../bal/independent) · [Primary raw measurements and payloads](../bal/original)

The independently written checker joins all 12 seed/size cells and 24 byte-identical complete fork-specific wire archives across both collections. It independently regenerates ABI calldata from the original unencoded CLOB commands, decodes all legacy signed bytes, checks chain ID, target, nonce, value, gas parameters and exact stable cancellation-first command ordering, then checks that both forks got identical transactions. It reconstructs RLP BAL byte sizes, Keccak hashes, account and storage counts from each Amsterdam payload. Each pair of siblings has identical transactions, parents, economic roots and BAL, and differs in its marker and block hash. The checker also checks complete execution-stage state and receipt digests, the observed on-chain roots and status/fill projections, both stage sums, fresh execution and validation observations and paired timing ratios. Dropping a seed/size row, editing a stage sum or substituting a state projection each failed the corresponding check. [Checker](../../../experiments/iteration2/bal-independent/verify.py) · [Six-seed medians and full ranges](summary.csv)

| Results measured as median per-seed wall time ratios | Primary | Independent |
| --- | ---: | ---: |
| Same-fork BAL generation enabled / disabled, 32 commands first | 1.338 | 1.318 |
| Same-fork BAL generation enabled / disabled, 32 repeat | 1.275 | 1.252 |
| Same-fork BAL generation enabled / disabled, 128 first | 1.230 | 1.226 |
| Same-fork BAL generation enabled / disabled, 128 repeat | 1.227 | 1.174 |
| Amsterdam default / Osaka serial, builder plus receiver, 32 repeat | 1.360 | 1.308 |
| Amsterdam default / Osaka serial, builder plus receiver, 128 repeat | 1.314 | 0.971 |

The isolated generation toggle took longer at each median across both collections. The 128-command repeated sibling reversed direction on the aggregate builder-plus-receiver comparison. The same-fork Amsterdam default receiver also took longer at all four cell medians in both collections. Reth's source selects that execution path on a decoded BAL unless disabled, and the serial path can still rebuild the BAL and use BAL information in state-root work. The Osaka/Amsterdam aggregate also changes fork rules, wire size and validator work. These are synchronous loopback component measurements. The full node receipts expose transaction success and ordered fills. The separate in-memory core additionally checked return data and business rejection reasons. [Pinned execution-path selection](https://github.com/paradigmxyz/reth/blob/b9abbcc1b982755baa9021e6874e2e58936ca65f/crates/engine/tree/src/tree/payload_validator.rs#L1094) · [Pinned builder](https://github.com/paradigmxyz/reth/blob/b9abbcc1b982755baa9021e6874e2e58936ca65f/crates/rpc/rpc/src/testing.rs#L291)

From the repository root with the pinned BAL virtual environment, independently regenerate the CSV after both raw panels are present.

```sh
python experiments/iteration2/bal-independent/verify.py \
  results/iteration2/bal/original results/iteration2/bal/independent /tmp/bal-independent-summary.csv
cmp /tmp/bal-independent-summary.csv results/iteration2/bal-independent/summary.csv
```
