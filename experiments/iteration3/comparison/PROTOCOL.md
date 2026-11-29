# Four-validator B/C experiment

Issue [#84](https://github.com/sabunjpeg/clob-rs/issues/84) requires a live,
asynchronous HotStuff-family (B) and live, asynchronous MonadBFT (C) comparison.
The matched unit is the entire research validator implementation. The network and
consensus process must determine the order. A driver delivers application bytes,
introduces an interruption in separate trials and observes output. It supplies
no votes, certificates or finalization notifications.

## Admission to timing

First qualify C with the released 18-height, eight-command, seed-347 B fixture.
Give each of the four processes its own key, storage, socket, native execution
context and supplied body directory. Start from a public digest-only manifest.
Observe the missing/wrong first body before releasing it. Interrupt a validator
and allow the other three to verify at least one block whose body first became
available during the outage. Rejoin from its persisted state and observe all four
reach H18. A repeat with fresh keys and storage must qualify independently.

Independently verify the actual upstream signed ordering witness on every
canonical branch, bodies and normalized application IDs, native state and ordered
receipt roots, and the finalized carrier at H+3. For C use stock MonadState and
block policy, epoch roster, authenticated wire traffic, and independent BLS
verification of quorum evidence. Check that signing safety state and committed
work are durable before their outputs can be counted. Measure ordering, execution
and verified fills separately using local third-of-four timestamps and the
controller's observed third record. Monotonic timestamps come from one host.
Retain any incomplete run, explain it, and correct implementation errors before
proceeding. An unrelated component result cannot fill a distributed result cell.

## Collection

Use a single four-CPU-affinity host with its 4-CPU quota and 16 GiB RAM, one
sequential native evaluator per validator, four distinct local endpoints and
the same input/arrival code. Use 32 commands and 16 fills per nonempty block.
Use real durable storage on the same filesystem and separate fresh directories
per replica. Report the actual persistence points, timer settings, wire format,
transport, signer set, signed-envelope handling, worker counts and binaries
for each deployment. B uses QUIC and C uses signed protocol messages on local
UDP; those costs remain part of the implementation comparison. Production WAN
performance and an effect attributable solely to the consensus algorithm would
require different controls.

Calibrate independently with seed 907, eight prelude heights and 48 total
heights at 64 blocks/s. Use 24 divided by elapsed time between the third
verified events at heights 16 and 40 in each arm. Report calibration queue growth before calling it saturated. Where the rounded
rates would repeat or the minimum is below 0.05 blocks/s, record the failed
calibration and revisit the design before running a panel. Run both arms at 0.6, 1.0
and 1.5 times the smaller observed service rate, rounded to 0.01 blocks/s.
Release the measured workload only after quorum-verified H3 from an eight-block
prelude, with the same 20 ms scheduling lead. Save observed ordering, execution
and verification frontiers at that boundary and preserve each round history.
Use three paired primary workload seeds (911, 919, 929), plus one independent
seed (937), each at all three rates. Use separate middle-rate process-interruption
pairs (941 primary, 947 repeat). At each load measure 12 seconds of offered
work rounded up to whole blocks, with 16–384 measured heights. Record actual
duration. Use a fresh process/roster/database per arm. Randomize pair and
within-pair order with seeds 953/967. On timeout retain raw censored data and
coverage. Keep fault cases distinct from normal rates.

Reuse the prior finite-window criteria, raw event/archive schema, scheduled to
third-replica nearest-rank p50/p95/p99 and release/deadline accounting. A pass
requires at least 99% of batches delivered within 1 s, achieved verified
throughput in the final three quarters at least 95% of offered rate, and
final-quarter mean pending blocks exceeding first-quarter mean by at most
max(3 blocks, 2% of offered cohort). Show all paired load/seed results and
independent direction. For recovery report returning node's time to catch up
to the quorum height at relaunch and continued progress while down. A normal
node outage is a distinct measurement from a targeted leader interruption.
Report peer bandwidth from process-scoped UDP measurement in separate dedicated
diagnostic runs; any unavailable metric must be identified explicitly.

## Separate diagnostics

Use the shared seed-347, 18-height, eight-command qualification trace, fresh
keys and the same 150 ms pacemaker parameter in each arm. For targeted outage
withhold H1 until an elected proposer requests the missing body. In C also
retain its actual CreateProposal round. Before H1 exists, B can reach that
application gate only by building the elected proposal. Kill that process,
release H1–15, await quorum verification of H8, rejoin it, release H16–18 and
require full-prefix verification on all four. Preserve the witness, kill and
release times, third-observed verified events and public certificates.

In a separate intact run, trace successful UDP send syscalls per validator.
Measure from the first body release boundary until all four verify H18. Record
per-roster-peer UDP payload bytes, including QUIC overhead where applicable,
and count self-addressed sends separately. Bandwidth includes protocol traffic
for empty finality carriers in the same window and excludes network-layer
headers. Report the traced diagnostic apart from the untraced load panel.
