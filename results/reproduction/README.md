# Independent correctness runs

The reviewer built the RQ1 adapter at `235d02ece9d134df341ee85c6d09d30779dc660d` and RQ2 scheduler at `b19e9d09f51d6bea9f72f217a48184b8f8f3eb5c` in fresh detached cloud checkouts. These runs used the same four-CPU, 16-GiB host as development. Each output records the measured executable hash. The review addressed issues #14, #23 and #35.

## Independent reference

The Python model keeps total wealth per owner and derives reservations by scanning every live order across all books. It sorts candidate makers by price and arrival when matching. It tracks accepted IDs globally. The implementation under test stores free and reserved balances directly and maintains live order indexes. The reference model imports neither the Rust engine nor the EVM adapter. Its frozen SHA-256 is `891d8cd5fd30c981d9005bfb4e44ee5a9f1388f90dfb25e3d553ced0bdb9104b`.

Seeds 241, 9907 and 95811 each produce 374 commands per schema. They exercise zero and maximum IDs, cross-book reservations and released funds, newly credited maker accounts, stable cancel ordering, self-trade rollback, malformed business orders and all nine v1 business rejection codes. The same model reproduced the hand-calculated edge fixture's v1 genesis, final-state and ordered-receipt digests. Inputs intentionally contain many rejected commands to exercise correctness.

| Evidence | Scope | Observed outcome |
| --- | --- | --- |
| [EVM reference checks](evm-correctness.json) | Three full v1 traces and the first 171 commands of each | All six runs matched the independent final-state and receipt hashes. The adapter additionally compared native and VM state after every command on the prefixes. |
| [Standard EVM cases](evm-standard.json) | Existing hand-calculated v1 case, two archived 10,000-command workloads and eight generated 120-command traces | All 11 passed in the reviewer checkout. |
| [Scheduler reference checks](scheduling-correctness.json) | Three v2 traces under sequential execution and static, optimistic, dependency and empty-hint fallback methods at 1, 2 and 4 workers | All 39 runs matched every full ordered receipt and the entire final snapshot. Each empty-hint run fell back for all 374 commands. |

## Reproduction

Run the following commands from the checkout containing these verification scripts. Use a writable directory for the checkouts and reports. Python 3, a Linux x86-64 host and the repository Rust toolchain are required. The EVM build script verifies the pinned Solar archive and builds the locked adapter. The newly generated reports include a status field and the complete source SHA. The initial raw correctness reports retain their original metadata, including abbreviated but unambiguous SHA identifiers.

```bash
review_dir=$(mktemp -d)
git worktree add --detach "$review_dir/evm" 235d02ece9d134df341ee85c6d09d30779dc660d
git worktree add --detach "$review_dir/scheduling" b19e9d09f51d6bea9f72f217a48184b8f8f3eb5c
(cd "$review_dir/evm" && bash experiments/evm/build.sh)
(cd "$review_dir/evm" && python3 experiments/evm/verify.py "$review_dir/evm-standard.json")
(cd "$review_dir/scheduling" && cargo build --release --locked --manifest-path experiments/scheduling/Cargo.toml -j1)
python3 -B experiments/independent/verify_evm.py "$review_dir/evm" "$review_dir/evm-correctness.json"
python3 -B experiments/independent/verify_scheduling.py "$review_dir/scheduling" "$review_dir/scheduling-correctness.json"
python3 -B experiments/independent/oracle.py "$review_dir/frozen"
```

The generator's input and expected snapshot/receipts JSON files preserve exact bytes for independent inspection. Check ordering and state equality across all methods. Timing fields in correctness mode serve internal diagnostics only.

## Paired timing replication

The reviewer repeated the complete bounded RQ1 and RQ2 panels in an exclusive measurement slot, one panel at a time. The RQ1 replication used independently built adapter and Solar artifacts and the original frozen input manifest. The RQ2 replication independently regenerated the inputs from the pinned generator. Both used the same seed sets, method order and host budgets as the original collections. Paired seed-level median estimates and each replication range are reported separately.

The following commands show the independent invocations with portable paths. Supply the original RQ1 prepared directory containing `inputs.json`, profile configs and exact traces. To regenerate those inputs, use `prepare` as documented under `experiments/paired/` at the runner revision. The compare command requires complete original and reproduction artifacts.

```bash
git worktree add --detach "$review_dir/paired" 8733a7317d7a18bf9ade68715b956662a933fd40
cpu=$(python3 -c 'import os; print(min(os.sched_getaffinity(0)))')
taskset -c "$cpu" python3 "$review_dir/paired/experiments/paired/rq1.py" measure "$review_dir/evm" "$original_inputs" "$review_dir/rq1-repeat"
python3 -B "$review_dir/scheduling/experiments/scheduling/pilot.py" measure "$review_dir/rq2-repeat"
python3 -B experiments/independent/compare.py rq1 "$original_rq1" "$review_dir/rq1-repeat"
python3 -B experiments/independent/compare.py rq2 "$original_rq2" "$review_dir/rq2-repeat"
```

| Pilot | Reproduction | Agreement and timing variance |
| --- | --- | --- |
| RQ1 sequential, four profiles × six seeds × two methods | [Run manifest](rq1-repeat/manifest.json) · [120 phase records](rq1-repeat/raw.jsonl.gz) · [Paired effects](rq1-repeat/variance.json) | All 48 measured rows matched the original digests, business outcomes, filled lots and gas. The original and reproduction median EVM/native time ratios were 84.70 and 82.48 for aggressive, 75.09 and 72.77 for balanced, 69.84 and 69.43 for cancellation-heavy, and 68.99 and 67.35 for cancellation-surge. |
| RQ2 bounded, five scenarios × six seeds × ten methods/worker combinations | [Run manifest](rq2-repeat/manifest.json) · [300 observations](rq2-repeat/observations.jsonl.gz) · [Paired effects](rq2-repeat/variance.json) | All 300 original and reproduced observations matched trace, genesis, final-state and receipt hashes and business counts. All four-worker median speedups stayed below one. For four-worker static partitioning, the uniform scenario gave 0.140× originally and 0.143× on repetition. The shared-account scenario gave 0.418× and 0.377×. |

These medium-to-short component runs share the host and synthetic traces. Reproduction measures run-to-run variation on those inputs. New machines, workloads and implementations require their own measurements. The [packaged verification rerun](packaged-checks.json) records the full source and binary hashes for the independent EVM and scheduling correctness entry points.

## Scheduled-arrival replication

The RQ2 finite-window replication used a clean release build at `417ab611f2b397be3f1ab844f512f04e203be35f`. The load generator consumed the original bounded primary calibration and repeated both workloads, six seeds, four methods and ten offered rates per workload. An independent endpoint checker integrates a timeline of arrivals and completions to derive backlog, using exact rational arithmetic for each quarter-window average. It also reconstructs scheduled arrivals, deadline completion, maximum producer lateness, drain, nearest-rank p95 and the finite pass criterion. It checks complete semantic outputs between collections. Throughput eligibility is conditional on the short 24-block windows.

```bash
git worktree add --detach "$review_dir/scheduling-load" 417ab611f2b397be3f1ab844f512f04e203be35f
(cd "$review_dir/scheduling-load" && python3 -B experiments/scheduling/load.py "$original_rq2/observations.jsonl" "$review_dir/rq2-open-repeat")
python3 -B experiments/independent/check_flow.py "$original_rq2_open" "$review_dir/rq2-open-repeat"
```

Across 480 paired seed/workload/method/rate cells, inputs, states, receipts and business counts reproduced in every cell. The independently reconstructed finite-window pass/fail results agreed between collections in 449 cells. For uniform sequential execution, the highest tested rate at which all six seeds passed shifted from 524,288 to 262,144 offered commands/s. Shared-account sequential and static execution both repeated at 262,144. At least one scenario/method combination changed between having and lacking an all-seed pass. See the complete pass counts and supplied rate grid before interpreting any individual crossing. [Manifest](rq2-open-repeat/manifest.json) · [480 raw event records](rq2-open-repeat/observations.jsonl.gz) · [Reconstructed endpoints and counts](rq2-open-repeat/endpoints.json)

## Multi-book Solidity and native prefixes

The independent wealth/pledge model generated three deterministic, three-book traces for seeds 241, 9907 and 95811. At each of 162 batch boundaries, the verifier sampled the deployed Solidity contract's full reachable state via getters and compared it with the model's independently computed balances, open orders, priority and consumed IDs. The native sequential executor and the EVM each produced identical ordered receipts for all 1,122 commands. The EVM input adapter and native decoder also rejected the directed malformed boolean order ID. Recompiling the contract with pinned Solar produced byte-identical ABI, bytecode and method selectors. See `evm-markets-prefixes-final.json` for the verified revisions, binary hashes and all prefix commitments; the earlier valid-trace checks at `ec05532` are retained separately.

After building the verified EVM checkout with `experiments/evm/markets/build.sh`, run the independent verifier from the checkout containing these fixtures. The native checkout may be the same EVM checkout where the v2 build also built its native oracle.

```sh
PYTHONDONTWRITEBYTECODE=1 python3 experiments/independent/verify_evm_markets.py \
  /path/to/evm-v2-checkout /path/to/native-v2-checkout /tmp/evm-v2-prefixes.json
```
