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
