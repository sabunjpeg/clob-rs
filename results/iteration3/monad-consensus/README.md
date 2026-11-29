# Four-validator native Monad qualification

Four independent processes hosted the pinned Monad consensus state machine. Each ran a native CLOB evaluator and held one secp256k1/BLS validator identity. A controller supplied the same eighteen batches used by the earlier QUIC qualification. Each batch created four fills from eight orders. The controller waited for a blocked missing body, provided a wrong body, released the correct input, and confirmed all four validators had verified height 2. While one process was stopped, all three survivors verified height 8, whose bytes were first released after the stop. Restart used the affected process's original identity and both its consensus and native journals. All four subsequently verified every workload batch through height 18.

| Build and qualification | Max admitted unexecuted | Vote sends during observation | Sent before current execution | Outcome |
| --- | ---: | ---: | ---: | --- |
| Initial dev, opt-level 1 | 3 | 141 | 50 | All phases passed |
| Dev with original-signature replay check | 3 | 146 | 63 | All phases passed |
| Frozen release, opt-level 3 and thin LTO | 3 | 150 | 53 | All phases passed |

Votes include sends to multiple destinations. Identity and round deduplication yields 84 distinct release vote decisions across the four complete validator logs. The release run retained 22 durable finalized heights on each node. Height 18 normalized to `cd3c5a03d291e4dbf8781282a543376a67927b2af8296c48d087a0defb15eab2`; the delayed anchor at height 21 normalized to `9cb355f508142b9b22f1e0a62e0c277e3b146959465d7c915abf9d18cecfb8e2`. The signed upstream Monad header identities differ from those common application commitments and are retained separately. The largest outbound signed consensus envelope in the release qualification was 2,806 bytes. The UDP adapter has a 60 KiB one-message cap; that cap also applies to responses generated during block synchronization.

Each directory contains a compressed public evidence tree under `certificates/` and the controller's qualification record. The tree contains exact packet bytes for each signed safety message, the input and signing-fence WALs, raw Monad header and body RLP, the durable finalized prefix, public validator roster and local native application journals. The protocol, build, and step-by-step WAL boundaries are described in [the harness notes](../../../experiments/iteration3/monad-consensus/README.md). The previously frozen [input batch bytes and oracle](../../iteration2/consensus/qualification/inputs/) reproduce this workload.

The consistent 75 ms artificial worker delay exposes overlap and bounded backpressure under four independently scheduled operating-system processes. The 150 ms parameter controls the actual Monad pacemaker, with UDP sent over localhost and no emulated WAN delay. Use the separate, delay-free open-loop panel for service and latency findings.
