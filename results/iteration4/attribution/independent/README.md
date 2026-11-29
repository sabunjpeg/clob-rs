# Independent repetition and vote chronology

A second operator generated the seed-1451 fixture from the detached controller `e33c794b14203843e566c1d55036f769c96ed96f`, checked every input byte and the shuffled plan against the primary operator’s preparations, and collected eight fresh four-validator runs in an exclusive slot. The received order, offers, binary fingerprints and all four startup pace readbacks matched the preregistration. Separate offline reconstruction verified every local execution result, all four finalized prefixes and their three-height-delayed signed commitments. Every independent proof object matches the archived copy. [All fresh signature reports](../audits/repeat) · [Independent release, clock and backlog results](metrics.json)

| Seed 1451 configuration | Scheduled-to-third-verified p95, ms | Change in mean pending blocks, last minus first quarter | Finite-window pass |
| --- | ---: | ---: | --- |
| Stock B | 1,037 | −0.22 | Yes |
| Stock C | 7,370 | 14.83 | No |
| C, 100 ms vote pace, 50 ms delta | 844 | −0.10 | Yes |
| C, 100 ms vote pace, 100 ms delta | 839 | −0.14 | Yes |
| C, 200 ms vote pace, 50 ms delta | 1,202 | −0.03 | Yes |
| C, 300 ms vote pace, 50 ms delta | 7,352 | 14.76 | No |
| C, 300 ms vote pace, 100 ms delta | 7,335 | 14.78 | No |
| C, 400 ms vote pace, 50 ms delta | 13,582 | 22.33 | No |

The 27 fresh C histories yielded all 1,540 requested proposal-to-next-proposal intervals with signed canonical proposal, third-distinct-voter and outgoing QC timestamps. Every measured parent-to-child round advanced by one. In the sole round with an outgoing timeout, all four validators sent a timeout at H46, round 47 in the primary seed-911 300/50 trial. That block was certified. Its height appears explicitly in the table. [Per-height landmarks](c-heights.csv) · [Per-trial trigger counts](c-cadence.json)

At a 24 blocks/s offer, the four 100/200/300/400 ms settings had median proposal intervals of 102.42/202.61/302.42/402.66 ms. All 635 observed distinct standalone votes came from `SendVote` WAL callbacks, including five callbacks naming the preceding round. At 4.92 blocks/s in the independent 100/50 trial, 232 of 240 first standalone votes came from incoming consensus messages and eight from the same-round vote timer. The 100/100 trial matched those counts. At 200/50, all 240 votes came from the same-round timer. The realized cadence at 100 ms tracked the slower body offer. [Causal timings and classifications](c-cadence.json)

The syscall experiment’s 60 summary combinations, covering 660 statistics, independently matched an interval-boundary sweep. We checked tracee PIDs and all 76 per-thread files across the two implementations. For the B offer horizon falling after process shutdown, the end is bracketed by B’s shutdown and the next same-host trial’s startup cross-clock reads. Cluster time with any traced synchronization call in flight was 1.52% for B and 20.60% for C in the offered windows. [Independent syscall and matched-control checks](sync-checked.json)

In the separate traced C run, 42 of 60 heights had exactly three observed standalone voters and 18 had four. The untraced C control had two such three-voter heights and 58 with four voters. Of 59 adjacent-height pairs, 31 shared only two voters under tracing and zero did in the untraced control. The median interval between first votes by the same physical voter was 306.34 ms traced and 302.36 ms untraced. Yet mean spacing between aggregate canonical proposals was 255.57 ms traced and 302.75 ms untraced. All 198 observed traced votes came from timer inputs, with 41 callbacks carrying the preceding round number. The untraced control had 237 timer inputs and one incoming message for its 238 votes. Body delivery p95 was 2.27 ms traced versus 1.69 ms untraced. At each run’s verified p95 height, scheduled-to-third-admission time was 3.21 s traced and 5.86 s untraced. The two fresh rosters and runs give one observed contrast, with both voter participation and tracing conditions changing. [Independent trace and vote comparison](sync-cadence.json)

## Reproduce

Use the public campaign and syscall archives, their restore instructions, the documented crypto Python environment and the two compiled vote checkers. Set the variables below to their restored paths. The sibling full proof sets are compared as decoded JSON. Each executable command below writes to a fresh destination or a new file.

```sh
code=experiments/iteration4/independent
python -B "$code/panel.py" "$campaign" "$b_checker" "$c_checker" "$out/repeat-replay" --panel repeat
python -B "$code/fresh_cadence.py" "$campaign" "$out/cadence"
python -B "$code/sync_check.py" "$sync" "$campaign/primary" "$sync_summary" "$out/sync-checked.json"
python -B "$code/sync_cadence.py" "$sync/C" "$campaign/primary/911-C-stock" "$out/sync-cadence.json"
```

For one primary node, the durable journal ends with a 49-byte prefix for the next write. The full signature verifier reproduced the four H71 finalized prefixes and all 73 quorum certificates using only complete retained frames. It records the partial bytes and digest separately. The per-height timing reconstruction uses the same complete frames, and requires actual vote references to resolve. [Signed primary record](../audits/primary/911-C200-d50.json)
