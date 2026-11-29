# Independent multi-book differential checks

The pinned contract and both executables were built in a separate checkout of `ec05532c7d994e5200ffd9e43c30257fd3320372`. The original 30 generator traces and seven directed batch prefixes matched the native sequential oracle. A separately authored three-book input with two accounts then exercised maximum-width quote settlement, global ID reuse, wrong-book and wrong-owner cancellation, prefix-wide cancellation priority and a self-trade rejection. In total the 38 comparisons checked 46,148 commands.

For the additional 15-command input, the first trade transferred one lot at a maker price of 18,446,744,073,709,551,615. After a later sale at price 1, account 0 held two base and 18,446,744,073,709,551,614 quote units. Account 1 held zero base and one quote unit. Both reservations were zero. All three books were empty with next resting sequences 1, 2 and 1. The six accepted placement IDs were 0 through 5. The reviewer checked these hand-derived values in the full native record after matching it against the Solidity execution. The two cancellations, six placements, seven rejections and two fills also matched.

Run from the repository root with the pinned build toolchain and a fresh output path.

```bash
experiments/evm/markets/build.sh
python3 -B experiments/evm/markets/verify.py target/evm-tools/v2/recheck.json --extra experiments/evm/markets/max-cross.json
experiments/scheduling/target/release/clob-schedule replay experiments/evm/markets/max-cross.json seq 1
```

The raw verification file records the original name `v2-max-cross.json` of the independent input. Its bytes are retained in `experiments/evm/markets/max-cross.json`. The canonical digests are suitable for replay comparisons on other builds. This test covers four synthetic books sharing two assets and a prevalidated call envelope. No timing data were collected here.

The final admission-codec review ran those 38 inputs again at `4af83da915cde306bc67fc62cbd48efc2e589dbf` with adapter SHA-256 `ef1cf46f7a1042308f3343bf2fe06dcf60e9250685700d2fde2ded9336d6cdb3`. All mappings and checks passed. The adapter and Rust oracle also both rejected JSON booleans at 12 integer field positions. The exact observations and field paths are in [final-codec.json](final-codec.json).
