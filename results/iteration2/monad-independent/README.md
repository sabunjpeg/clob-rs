# Independent replay and cross-protocol verification

A clean research checkout at 16dc05d reproduced the four original Monad policy observations byte-for-byte. The policy binary SHA-256 was `49022872c7bb6960e9d641d541095a3fb4b36fe6e66cd2e2b4e06bdf546d7c78`. This rerun used the same executable. A separate Python checker at 3141ed9 built a native trace directly from the QUIC system's retained manifest and ordered input bytes, ran the actual delayed policy, and matched every normalized application ID, ordered receipt root and state root from genesis through the 18 workload blocks and three closing anchors. The QUIC bodies are application command bytes. The two protocols apply their own signatures and framing.

On the corrected debug overlap run all 72 verified QUIC events, including their anchored proposal IDs, matched the Monad policy results. On the earlier short-drain run the same check found complete verified prefixes of 8, 8, 8 and 2. The latter run stopped early at its independent progress requirement. These comparisons measure common application and anchor semantics. Each Monad branch lookup and commit-cache notification in this experiment ran in one Rust test process with the upstream production policy, mock consensus signatures and synthetic envelope accounts. There was no Monad validator quorum, certified elapsed time, crash recovery or consensus throughput measurement in these records.

The host and separately compiled C probe both received EPERM when requesting the ordinary empty two-entry io_uring. The cloud worker had four CPUs of quota, 16 GiB memory and zero reserved node-0 huge pages. These observations apply to this cloud configuration. Upstream's regular-file smoke procedure can use a sparse 4 GB file. The published 60 GB free-space guidance includes the Docker source-build cache. The production deployment also needs a qualified native state reader, deterministic replay and real validator ingress in addition to host prerequisites.

Run the four-case verification using the commands in the policy protocol. For the cross-protocol join, provide an output directory with no existing observations.

```sh
python3 experiments/iteration2/monad-independent/check.py \
  --policy "$POLICY" --oracle "$NATIVE_ORACLE" \
  --inputs "$QUIC_INPUT_DIRECTORY" --quic "$QUIC_RUN_DIRECTORY" --out /tmp/monad-cross-review
```

[Complete policy rerun](validated.jsonl) · [All four validators](overlap/cross-protocol-summary.json) · [Short-drain prefixes](cross-protocol-summary.json) · [Host facts](host.json) · [C syscall probe](ring.log)
