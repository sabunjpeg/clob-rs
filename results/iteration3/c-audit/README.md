# Independent verification of the MonadBFT research deployment

Two fresh release deployments of four equal-stake validators used the same optimized binary and application library, with separate key generation and separate durable directories. The original roster SHA-256 begins `abd7d8ed`, and the independently generated roster begins `0b24f619`. The binary digest was `13a435a09f4f6c9de4d94510447fb01c7bb62e55377460d7551c6cb3ca4516ba`; the native library digest was `d2b914c4fa1eadccec859a27524b59e9882cb0ce26618959cf82924bd5065548`.

| Signed evidence and application result | Original optimized run | Fresh independent run |
| --- | ---: | ---: |
| Distinct signed validator/round vote decisions | 84 | 85 |
| Native vote sends, including repeated destinations | 150 | 143 |
| Sends before execution of that height finished | 53 | 60 |
| Distinct non-genesis quorum certificates verified | 23 | 23 |
| Block round signatures verified | 23 | 23 |
| Individual timeout signatures verified | 41 | 38 |
| Maximum admitted heights still executing | 3 | 3 |
| Agreed durable finalized height on all four | 22 | 22 |
| Required filled heights fully confirmed on every validator | 18 | 18 |

One original process restarted against its existing durable records. The three survivors authenticated, finalized and executed a newly released batch at H8 during the outage. The returning validator then reported the corresponding verified result. For both deployments, the auditor verified every stored real block ID shared the same finalized prefix within a trial, reconstructed a locally available authenticated quorum for each finalization, and rebuilt the signed H+3 commitments from a separate native CLOB model. Distinct rosters and time-dependent real block headers produce separate upstream IDs between deployments. The strict input manifest and delayed application commitments matched across them.

The independent run's raw controller report and four public validator histories are in [independent-public.tar.gz](independent-public.tar.gz). Extract the archive in an empty directory. Run the [offline verifier](../../../experiments/iteration3/c-audit/audit.py) with the extracted `certificates` path, [frozen seed-347 inputs](../../iteration2/consensus/qualification/inputs/) and the compiled BLS verifier using the [reproduction commands](../../../docs/iteration3-c-design-review.md). The resulting report must reproduce [independent-qualification.json](independent-qualification.json). The original deployment and its two development runs were audited from the same type of public evidence. [Original public artifacts](../monad-consensus/) · [Original optimized audit](release-qualification.json) · [Development audit](development-qualification.json) · [Development replay-check audit](development-replay-qualification.json)

Offline controls check previously archived signed headers against the four public fixture keys and exercise the WAL reader on a complete input/fence record, altered checksums, missing trailing bytes, wrong node binding, invalid empty records and repeated frame numbers. [Signature controls](prior-wire-control.json) · [Journal controls](wal-control.json)
