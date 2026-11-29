# Finite scheduling load pilot

The primary sweep measured the clean scheduler at `417ab611f2b397be3f1ab844f512f04e203be35f`. All 480 cells replayed the expected traces, state transitions and ordered receipts. Each sweep submitted 11,520 blocks and drained 737,280 commands. The six seeds per method/rate each supplied 24 block-latency samples. The independent rerun matched all 480 semantic outcomes and agreed on the finite-window pass/fail classification for 449 of 480 cells.

![Block response and paired classification across offered rates](response.svg)

The figure plots median seed-level p95 latency against offered command rate. Each heatmap cell shows the number of passing seeds in the primary and independent runs. Shared accounts increase the static scheduler's opportunities to take its serial fallback. In these implementations, the sequential and static paths reached higher all-seed passing rates than the optimistic and conflict-DAG paths. The uniform sequential all-seed maximum moved from 524,288 to 262,144 commands/s on replication. In the shared-account grid, the static method passed at 262,144 in both runs despite lower intermediate primary pass fractions. This nonmonotonicity and occasional missed deadlines at the lowest offered rate limit the precision of any threshold.

The lowest tested rate was 16,384 commands/s. The optimistic method did not pass all six seeds at any offered rate in the primary run. The shared-account conflict-DAG method had the same unbracketed outcome on replication. Actual producer lateness, incomplete commands at the offered horizon, full drain and backlog are retained for each cell. Longer steady-state service capacity remains unresolved.

## Reproduce the figure

Use Python and Matplotlib (3.10.8 generated this figure). Run from the integrated repository root. The plotting script checks per-cell input and output identity between runs before rendering the figure.

```sh
python3 experiments/scheduling/plot_load.py \
  results/scheduling/load-primary/observations.jsonl.gz \
  results/reproduction/rq2-open-repeat/observations.jsonl.gz \
  /tmp/rq2-response.svg
```

The primary archive is an exact gzip compression of the original JSONL. The manifest identifies the executable, resource budget, seed schedule and calibration file. The independent evidence is recorded in commit `78e6272333941967b06f3d90db275df9a0a7fa55`. [Open-loop execution protocol](../../../docs/scheduling-load.md)

## Longer controlled study

Use a dedicated machine with pinned logical CPUs, a separate measured producer budget and controlled background services. Pre-generate longer traces with unique IDs, stable book depth, funded trading accounts and a measured operation mix throughout the window. Preserve a continuous ledger and canonical block stream per run. Use a warm-up of at least 15 seconds, a 60-second measured interval and at least 10 independently seeded, paired repetitions with randomized method order. Reset genesis between replicates and replay each exact input with the sequential oracle. Test adjacent rates around the observed pass/fail transitions and lower rates for configurations that lacked an all-seed pass. Publish per-rate pass fractions and paired uncertainty, wall-clock producer lateness and backlog slopes alongside latency quantiles. Extend the grid until stable low-load passes and persistent high-load failures bracket the transition. Keep cells with nonmonotonic pass fractions in the published evidence.
