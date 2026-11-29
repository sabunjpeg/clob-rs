# Validator host profiling

The optional profiler records where the existing single-threaded host spends wall time. Each validator writes independent 100 ms interval records to a diagnostic directory. Consensus choices, signatures, application input checks, ledger calls and durable writes retain their order. The unmodified release from the prior study is the stock timing arm. Compare the rebuilt, unprofiled default-pace arm with stock to measure rebuilding and instrumentation overhead. Compare recorded profiles only within the separately instrumented diagnostic runs.

## Running a profile

Stage the pinned upstream checkout and the original research crate using `experiments/iteration3/monad-consensus/stage.py`. Apply `experiments/iteration4/pacing/stage.py` to its staged `monad-clob-harness` package. Build with the compiler, locked dependencies and native shared library in the [release receipt](../../../results/iteration3/monad-consensus/release/build.json), then set the following variables **in the actual validator environment** before launching the four validators.

```sh
export MONAD_CLOB_PROFILE_DIR=/absolute/path/to/new-trial-profiles
export CLOB_RESEARCH_VOTE_PACE_MS=100
export CLOB_MONAD_DELTA_MS=50
```

Each launch creates `nodeN-PID.jsonl`; reuse of an existing PID-specific pathname fails explicitly. The comparison campaign forwards the settings after constructing its sanitized validator environment. Omit the profile directory to run the same executable without sampling. The qualifying run used 100 ms vote pacing, 150 ms pacemaker delta and the prior 75 ms synthetic application-worker delay. The throughput runs use the registered workloads and their own worker settings.

```sh
MONAD_PROFILE_QUALIFIER_PACE_MS=100 MONAD_CLOB_PROFILE_DIR=/tmp/qual-profile \
python3 -B experiments/iteration3/monad-consensus/qualify.py \
  /path/to/clob-monad /path/to/libclob_pipeline_eval.so \
  results/iteration2/consensus/qualification/inputs /tmp/fresh-qualification \
  --controller experiments/iteration4/profile/qualifier_controller.py

python3 -B experiments/iteration4/profile/summarize.py /tmp/qual-profile
python3 -B experiments/iteration4/profile/summarize.py /path/to/trial-profiles \
  --report /path/to/trial/run.json --window offered
```

The reducer uses whole intervals whose endpoints fall in the specified window. `offered` uses scheduled start through horizon. `drained` uses scheduled start through the recorded trial end. `service` uses the third local verified times at H12 and H40, following the registered capacity contrast. The default `all` also covers prelude, resumed process lifetimes and final drain. Per-PID sampling occurs at host loop boundaries, so SIGKILL can leave a final partial diagnostics line and an unsampled tail. The reducer counts partial bytes and reports covered wall time. It checks per-process contiguous samples and disjoint intervals across a validator's process lifetimes.

## Reading one interval

| Field or operation | Meaning |
| --- | --- |
| `start_ns`, `end_ns` | Host `CLOCK_MONOTONIC` timestamps. The sleep and operation clocks use Rust's monotonic `Instant`. |
| `process_cpu_ns` | `CLOCK_PROCESS_CPUTIME_ID` elapsed across all threads, including the application worker and runtime helpers. CPU time divided by covered wall time gives cores used by that validator. |
| `encode_wal_input`, `wal_input` | RLP encoding and the complete input-frame append with its original persistence boundary. |
| `update_*` | Elapsed `MonadState::update`, by incoming event. Proposal messages and other incoming consensus messages are counted separately. Synchronous validation, coherence and application admission invoked inside the state machine are charged here. Executing a scheduled native job on its separate worker is outside this wall-time bucket. |
| `publish` | Complete router publish call. `signed_wire_store`, `wal_fence` and `udp_send` are nested suboperations. Wire and fence operations include identical retransmissions and fast idempotent returns. A UDP send operation counts one router command, which may have multiple destinations. |
| `ledger_commit`, `ledger_fetch`, `application_commit` | Durable header/body/finalized marker operations and fetches, plus the separate native provider commit callback. A commit can repeat an existing proposed or voted item. |
| `prepare_proposal`, `proposal_unavailable`, `proposal_requested` | Time spent on a successful preparation or an unsuccessful retry while there is a pending request, and the count of new requests. |
| `idle_no_proposal`, `idle_pending_proposal` | Actual elapsed OS sleep after polling yields no actionable input, separated by whether the host has a pending proposal request. A sleeping host can still have active application-worker threads. |
| `idle_with_vote_timer` | Overlap between sleep and an installed SendVote timer. This measures coexistence and cannot by itself attribute the full sleep to that timer. |
| `timer_scheduled_delay`, `timer_fire_lateness` | Requested durations and observed nonnegative lateness of fired SendVote, pacemaker and block-sync timers. Counts distinguish repeated/replaced schedules from actual fires. Duration includes deliberately configured delay; lateness excludes it. |
| `ready_after_timer_start_ms` | The three upstream p50/p90/p99 gauges. On successful eligible consecutive-round votes, stock Monad records protocol-clock time from its preceding vote timer's start to readiness. Its rolling five-minute window can include warm-up. A zero gauge can also indicate no eligible upstream samples. The reducer retains each validator's last gauge snapshot in the selected period. |

All operation and timer statistics include a count, total and maximum in nanoseconds. The aggregate wall budget sums simultaneous work on four separate validator host threads. It uses exclusive top-level operations and reports the remaining duration as `other` (loop bookkeeping, decoding, tracing, sampling and other uninstrumented calls). The wall budget and process CPU capture different quantities. Simple sums of publish, its suboperations and sleep with/without a timer would double-count time.
