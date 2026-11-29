# Multi-book spot scheduling experiment (v2)

Issue #4. All books trade the same base and quote units in this synthetic experiment. Owners have one balance per asset across books. This design isolates contention between market books and account balances. It does not model different base tokens or an external transaction envelope.

## Transition and replay

Genesis specifies the number of books and the fixed v1 funding records. Book indices start at zero. Replay groups prevalidated `(book, command)` inputs in declared batches. Stable cancellation-first ordering is applied to the whole batch. Each receipt records the book index and the v1 receipt at the absolute position after this ordering. Each book starts with an empty order book and a resting priority counter of zero. Orders on different books never match. Only an accepted resting residual advances its book's counter. Every accepted placement consumes its ID globally. A cancellation searches the named book; a live order on another book returns `UnknownOrder`. Unknown owner precedes duplicate ID on placements. A business rejection changes no exchange state. Invalid book indices and invalid trace versions are input errors outside the timed transition.

The oracle runs the existing v1 matching and settlement engine on the selected book using the shared account map. Actual maker accounts therefore receive or spend the same shared collateral used on every other book. The canonical snapshot contains the schema version, supplies, sorted shared accounts, ordered books with priority and sorted orders, and the sorted set of globally consumed IDs. A one-book replay projects back to the v1 snapshot and ordered receipts. The verification step independently recomputes all reservations and both genesis supplies from the snapshot.

## Methods

1. **Sequential.** Execute in canonical order directly against the shared ledger.
2. **Static market partitioning.** Group each batch by book in canonical per-book order. Derive conservative account and ID footprints, including resting and newly submitted maker owners. Parallelize wholly independent partitions; fall back to canonical execution for an overlapping batch. Merge receipts by original position.
3. **Optimistic.** Take bounded groups of speculative projections on one committed snapshot. Validate book, account and ID reads before publishing in canonical order; replay an invalidated projection once against the current state. Rejected commands and dynamically discovered counterparties participate in validation. Record attempts and retries.
4. **Conflict specification.** Build a canonical-order dependency DAG over conservative book, account and ID resources. Include candidate resting maker owners and earlier possible resting placements on the same book, even when counterparties are unknown at submission. Execute independent nodes at each level with the same bounded worker budget. Include graph construction, speculation, validation, ordered receipt assembly and fallback in the timing. The artifact evaluates this conservative implementation. It makes no claim to reproduce the complete AFT algorithm or production Block-STM.

All parallel workers manipulate isolated projections. A private shared ledger and validated publication prevent callers from injecting account maps into a book. Only validated trace input is scheduled. A supplied incomplete access declaration must fall back before any state publication that depends on the declaration. Tests cover cross-book double spending, global duplicate IDs, same-batch new maker counterparties, cancellation order, fills, rejection atomicity, version conflicts and replay equivalence over seeded workloads and worker counts.

## Evidence boundary

Report fixed-trace in-memory block times (including all scheduling), throughput, number of blocks, retries, fallback, graph construction time and graph levels. Offline generation, genesis, invariant checking and digest computation are separate. Freeze a pilot matrix over worker count, market concentration, account sharing and batch size before measurement. Use paired seeds, random method order, clean release binaries and a single reserved run slot. Keep raw timings and canonical digests, then independently reproduce. Closed-loop replay supports component measurements only.
