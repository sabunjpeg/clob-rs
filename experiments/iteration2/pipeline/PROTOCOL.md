# Four-validator execution pipeline panel

The independent protocol design and its fixed-body scope are in
[the application design](../../../docs/iteration2-consensus-design.md). Treat this
as a four-process development-host experiment. Each process has one Tokio worker,
one native executor, its own SQLite history and its own payload directory. Include
the binary profile, upstream and patch revisions and dynamic library digest in
the archive. Each pair uses the same four CPUs, host quota, executable, D=3,
batch bytes, scheduled load and network settings. QUIC uses local UDP. The
50 ms network-delay setting configures the client's pacemaker. It is not an
emulated WAN link.

Each block contains 32 commands across four markets. A matched pair of orders
produces one fill. The controller prepares an independent application oracle,
gives nodes only a digest manifest, and delivers the full bodies against an
open-loop schedule. Retain four delivery timestamps per height. A prelude of
eight blocks must reach quorum-verified height 3. Record actual ordered,
executed and verified heights at the measurement boundary. A tail of empty
blocks permits honest verification of the last measured height.

## Panels and decision rules

Before performance collection, pass the independent native replay checks,
application rejection checks, four-member publication/finality smoke test, and
the normal interruption/restart exercise. Retain failures. Use immutable inputs,
an exclusive measurement window and fresh keys, databases and processes per
trial. Keep a build-qualification result distinct from measured runs.

Calibrate each mode with 48 filled blocks at 64 blocks/s and seed 701. Compute
its observed service estimate as 24 divided by the time in seconds between
the third local verified timestamps for heights 16 and 40. Use the smaller
estimate as a common scale. Round 0.60, 1.0 and 1.50 times this estimate to the
nearest 0.01 blocks/s with a floor of 0.05. Calibrations are separate from the
reported workload. Use seeds 709, 719 and 727, pair the modes for each rate and
seed, and randomize pair order and within-pair order with seed 733. Run each
offered window for approximately 30 seconds, rounded up to whole blocks with
a minimum of 16 measured blocks. When a chosen rate would require more than
1,000 measured heights, use 1,000 and report actual duration. Independently
repeat all three rates with a fresh trial order and seed 739. Use a separate
interruption trial per mode at the middle rate. Kill node 3 at one-third of the
offered window, restart it after one second, and retain all four histories. For
timeouts retain the failed scheduled cohort. Never silently replace it with a
more favorable rate or sample.

Compute each latency from the scheduled body arrival to the third distinct
replica reporting the matching original height and block ID. Measure durable
ordering, native execution, verified execution and time the controller observed
the third verified event separately. Every measured body contributes the same
16 fills. Per-trial height quantiles therefore equal fill-weighted quantiles.
Use nearest-rank p50, p95 and p99, median paired ratios and all seed-level
observations. Each rate has only three primary pairs. Report directions and
ranges and avoid population-level inference.

The steady throughput numerator counts quorum-verified nonempty blocks in
the final three-quarters of the offered window, including warm-up bodies
that complete in that interval. Credit no post-horizon drain. A finite window
passes when at least 99% of bodies reach all four inboxes within one second
of schedule, steady verified throughput reaches 95% of offered throughput,
and final-quarter mean scheduled-to-verified backlog exceeds first-quarter
mean by at most the greater of three blocks or 2% of measured blocks. Report
the highest rate passing for every primary seed; if the top tested rate passes
it is a lower bound for this panel. Report measured durations, command and fill
rates and the time to drain. Report separately the peak and time-average
ordered-but-unexecuted count per node, maximum admitted-but-unexecuted count
and the share of votes that preceded local execution. For the returning
validator measure time from relaunch to its locally verified height matching
the quorum height at relaunch. Require a new local verification event after relaunch
and the post-restore ready event. Record whether it already knew that height
before the outage, then check all four reach the final height. Saturation in the
calibration requires observable backlog; label an unclipped rate as an observed
service bound.

The archive contains each trial's hashes, settings, launches, arrivals,
event file, third-observation timestamps, four public certificate histories
and public key roster. Independently replay each input, verify the roots and
ordered receipts, and cryptographically check the signed commit witnesses.
