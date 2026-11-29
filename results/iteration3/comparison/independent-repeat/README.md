# Independent paired B/C verification

The independent operator regenerated the frozen seed-937 and seed-947 inputs and started four new validator identities for each of eight randomized trials. All eight completed. The independent reducer rebuilt the full CLOB state and receipt commitments, delayed H+3 application anchors, replica and observer timestamps, final-three-quarter service, backlog integrals, finite-window rules and return-to-quorum timing from the raw inputs. Each separate proof records the consensus-specific signed witnesses authenticating its four durable local histories. The B and C BLS executable hashes, verifier versions and observed outcomes are in the manifest. [All independent observations](metrics.json) · [Verifier provenance](manifest.json)

| Offered blocks/s | B verified p95 | C verified p95 | B finite-window pass | C finite-window pass |
| ---: | ---: | ---: | --- | --- |
| 1.97 | 11.20 s | 2.07 s | No | Yes |
| 3.28 | 1.85 s | 1.80 s | Yes | Yes |
| 4.92 | 1.04 s | 7.10 s | Yes | No |

At 3.28 blocks/s the interruption trial's returning node took 56.05 ms in B and 313.42 ms in C to reach the quorum-verified height at relaunch. The quorum progressed two verified heights in each outage. All three rates used 32 real CLOB commands per filled height, a candidate delay of three, four local validator processes, and the same publisher and host resource limits. The timing windows include outstanding prelude work. This is a comparison of the two complete research implementations at these three tested offers. The different protocols, transports and durability operations limit attribution.

The signed C verifier recovered the body of a single unfinalized H53 trailer header at seed 937 and 3.28 blocks/s from its local authenticated proposal in the write-ahead log. All four canonical commit cursors were H51. The check requires every finalized header and body to be present in that node's own ledger. At seed 937 and 1.97 blocks/s the C verifier checked Vote-domain shares carried in authenticated incoming Timeout envelopes before the recorded H20 finalization marker. All four validated the entire declared prefix in both cases. [Low-rate C proof](937-1.97-C.json) · [Middle-rate C proof](937-3.28-C.json)

## Reproduce

Extract the independently stored repeat trial trees and reconstruct the matching inputs as documented in the comparison runbook. The first eight arguments below identify the raw directory, regenerated bodies, fresh proof output, B verifier script and executable, C Python interpreter, C verifier script and executable. The C Python environment requires the packages specified with its independent audit.

```sh
python3 -B experiments/iteration3/bc-review/proofs.py "$RAW_REPEAT" "$PREPARED_INPUTS" "$FRESH_PROOFS" experiments/consensus/verify_trial.py "$B_BLS_CHECKER" "$C_PYTHON" experiments/iteration3/c-audit/audit.py "$C_BLS_CHECKER"
python3 -B experiments/iteration3/bc-review/metrics.py "$RAW_REPEAT" "$PREPARED_INPUTS" "$FRESH_PROOFS" /tmp/bc-independent-metrics.json
```

[Matched collection and finality definitions](../../../../experiments/iteration3/comparison/PROTOCOL.md)
