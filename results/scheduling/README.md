# RQ2 bounded component experiments

The results use the scheduler at `b19e9d09f51d6bea9f72f217a48184b8f8f3eb5c`. The correctness pass compared the full snapshot and every individual ordered receipt for 300 method/scenario/seed cells. The primary pass replayed the same 30 deterministic inputs in randomized paired order, with a separate full warm-up and one measurement for each of the 300 cells. Both manifests record completed status, a clean checkout and the same release binary hash. Each input can be regenerated from the scenario and seed in its row using `experiments/scheduling/generate.py`.

The primary measurements ran on Debian 13 with a four-CPU quota and affinity 0–3 on an AMD EPYC 9V74. The two streams contain 300 rows each and preserve every executed cell. The primary records include individual block timings and realized placement, cancellation, rejection and fill counts. The correctness stream omits timing fields. The output hashes are over the typed, compact canonical Rust structures, with field order specified by their declarations. The full-snapshot replay CLI emits a JSON object for inspection; generic JSON reserialization can change its field order.

See [the frozen design and rerun commands](../../docs/scheduling-pilot.md).
