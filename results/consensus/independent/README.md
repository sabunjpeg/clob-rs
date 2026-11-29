# Reproduction of the four-replica checks

A clean `a88d4df` checkout ran the stock and observer scripts independently. The Linux executables from the candidate builds had the same SHA-256 as the original run. The verifier reused the binaries, generated new keys, selected new loopback ports and started both networks with empty databases. The Go source checkout and Monad consensus-state checkout matched the recorded revisions. Reproduction commands and the candidate build recipe appear in the project’s feasibility report. [Consensus feasibility](../../../docs/consensus-feasibility.md)

| Run | Healthy common prefix | One validator offline | Restarted fourth validator |
| --- | ---: | ---: | ---: |
| Unmodified QUIC example | 5 | 11 | 17 |
| Content-bound proposal and replay observers | 5 | 12 | 17 |

In both runs the remaining three replicas advanced five blocks beyond the highest tip observed immediately after process 3 exited. All four then agreed on a common prefix at least five blocks higher than the tip at the offline checkpoint. In the observer run the committed height for the archived input was 4 at every replica. The initial run observed height 2. Each fresh observer returned the exact archived final-state and ordered-receipt hashes and counts. The stock Go implementation's in-process test observed 62 matching blocks and 257 messages. Those counts vary across runs.

At MonadBFT revision `4d03eac861510cb0c09f80221e55b5ac430d09d0`, a separate invocation of the existing test binary passed the ledger proposal/commit test and the voted-versus-finalized QC test. Each log records one executed test. These results measure state-machine correctness with the upstream test configuration.

The host capability preflight matched the earlier JSON. Regenerating the stock checkpoint figure from the committed JSON produced byte-identical SVG, SHA-256 `4383ba43d1bdee0def3706276f5484f6a6499a1be886e9092d5ef00a8914d3be`. The figure represents observed checkpoint heights. The available runs leave full execution-finality latency and matched protocol performance unanswered.

A second worker reran the upstream four-state check against the retained build of `4d03eac` using `target/debug/deps/raptorcast-070073b28d3fcd57 --exact raptorcast_smoke_four_nodes`. One test ran and passed. The fixture’s four simulated ledgers each met the 60-entry minimum and prefix-agreement checks. The recorded 0.05 s is test-harness wall time. The fixture uses mock signatures and execution. [Independent test output](monad-raptorcast.log)
