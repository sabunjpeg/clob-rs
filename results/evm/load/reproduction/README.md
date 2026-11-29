# Independent reproduction of all 21 open-loop runs

A clean, separate checkout of `52b6d81f65ce29fc65cc35a9f4aeb664f893f6ab` rebuilt the REVM adapter, compiled the contract and regenerated the three canonical traces. The repeat used the frozen rates, order, completion criteria and CPU affinity 0,1 from the original sweep. Each invocation submitted 131,072 commands in 2,048 batches, draining the queue after the offer horizon. The two panels contain 5,505,024 completed commands in total. For every paired cell the input, state, receipts, gas and counts matched. The comparison script reconstructed every recorded queue count, horizon and drain event in all 42 invocations.

| Method | Offered commands/s | Passing seeds, first / repeat | Median batch p95 in ms, first / repeat |
| --- | ---: | ---: | ---: |
| Native | 38,800 | 3 / 3 | 0.196 / 0.150 |
| Native | 1,455,000 | 3 / 2 | 0.047 / 0.070 |
| Native | 2,473,000 | 3 / 2 | 0.091 / 0.847 |
| Native | 3,637,000 | 0 / 0 | 6.592 / 6.393 |
| EVM | 22,800 | 2 / 1 | 2.850 / 14.241 |
| EVM | 38,800 | 1 / 0 | 51.573 / 40.934 |
| EVM | 57,000 | 0 / 0 | 454.678 / 476.456 |

Each side of a pair uses three seeds. Each latency is the median across seeds of each run's scheduled-to-completion p95. A run passes when it meets all four finite completion, admission, latency and backlog conditions. In the common 38,800-command/s cell native passed all six runs and EVM passed one. Both highest tested offers failed all six runs. Several intermediate rates had different pass counts between sweeps. External scheduling jitter and brief windows restrict any operating-capacity inference.

The manifest and compressed raw observations retain the independently measured timestamps. An independent implementation checks both panels against their manifests and reconstructs the per-cell CSV. After integrating the primary measurements, reproduce that CSV from the repository root with standard-library Python.

```bash
python3 experiments/evm/verify_load_reproduction.py results/evm/load/sweep results/evm/load/reproduction > /tmp/clob-load-comparison.csv
cmp results/evm/load/reproduction/comparison.csv /tmp/clob-load-comparison.csv
```

To rerun the measured program, check out the measured source, build with `experiments/evm/build.sh` and run `taskset -c 0,1 python3 experiments/evm/open_loop.py collect experiments/evm/load-matrix.json target/independent-full-load`. Use a fresh output directory and verify that CPUs 0,1 are available.

[RQ1 execution](https://github.com/sabunjpeg/clob-rs/issues/17) · [Independent reproduction](https://github.com/sabunjpeg/clob-rs/issues/35)

## Lower EVM offer

After the original sweep, a separate matrix selected 11,400 commands/s, half of the original lowest EVM rate. The independent repeat at `bfc063e` retained the three seeds, fixed finite criteria, 131,072 commands per cell and the same CPU affinity. All three seeds met every criterion in both the first run and the independent repeat. Every command completed before the horizon. Median batch p95 across seeds was 2.797 ms initially and 3.052 ms on repetition. The exact input, initial state, final state, ordered receipts, EVM gas and counts agreed for each pair.

The additional raw records, manifest and per-seed CSV are in [lower-reproduction](../lower-reproduction/). Apply the same comparison script to the original lower-offer directory and this independent directory. These observations apply to the finite input sequence and measured cloud host.
