"""Compare synchronization call occupancy by sweeping concurrent entry and return boundaries."""
import argparse
from collections import Counter, defaultdict
import csv
from decimal import Decimal
import gzip
import json
import math
from pathlib import Path


def check(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def timestamp(value):
    return int(Decimal(value) * 1_000_000_000)


def read_calls(folder):
    calls, threads = [], Counter()
    paths = list(folder.glob("sync.*"))
    for file in paths:
        _, node, tid = file.name.split(".")
        check(node in "0123" and len(node) == 1 and int(tid) > 0, "unexpected child trace")
        node = int(node)
        threads[node] += 1
        for line in file.read_text().splitlines():
            if not line.strip():
                continue
            stamp, rest = line.split(" ", 1)
            t = timestamp(stamp)
            if rest.startswith(("--- SIG", "+++ ")):
                continue
            name, sep, tail = rest.partition("(")
            check(sep and name in {"fsync", "fdatasync"}, "unclassified trace event")
            fd, sep, tail = tail.partition(")")
            check(sep and fd.isdigit() and tail.lstrip().startswith("="), "malformed trace call")
            outcome, elapsed = tail.lstrip()[1:].strip().rsplit(" ", 1)
            check(elapsed.startswith("<") and elapsed.endswith(">"), "missing syscall duration")
            elapsed = timestamp(elapsed[1:-1])
            check(elapsed >= 0, "negative duration")
            calls.append((node, name, t, t + elapsed, outcome.strip() == "0"))
    check(set(threads) == set(range(4)), "trace does not cover all four nodes")
    return calls, [threads[n] for n in range(4)]


def duration_metrics(calls, lo, hi, node, method):
    boundaries = defaultdict(Counter)
    durations, errors, clipped = [], 0, 0
    for origin, syscall, enter, ret, ok in calls:
        if (node != "cluster" and int(node) != origin) or (method != "both" and method != syscall):
            continue
        if lo <= enter < hi:
            if ok:
                durations.append(ret - enter)
            else:
                errors += 1
        start, stop = max(lo, enter), min(hi, ret)
        if ok and stop > start:
            clipped += stop - start
            boundaries[start][origin] += 1
            boundaries[stop][origin] -= 1
    live = Counter()
    last, cluster, node_time = lo, 0, 0
    for time in sorted(boundaries):
        active_nodes = sum(v > 0 for v in live.values())
        node_time += (time - last) * active_nodes
        cluster += (time - last) * bool(active_nodes)
        live.update(boundaries[time])
        check(min(live.values()) >= 0, "negative active call count")
        last = time
    check(not any(live.values()) and 0 <= cluster <= node_time <= clipped, "sweep did not close")
    durations.sort()
    def percentile(p):
        return durations[(len(durations) * p + 99)//100 - 1] / 1e3 if durations else None
    return dict(calls=len(durations) + errors, errors=errors, p50_us=percentile(50), p95_us=percentile(95),
                sum_entered_ms=sum(durations)/1e6, clipped_sum_ms=clipped/1e6, busy_node_ms=node_time/1e6,
                any_busy_ms=cluster/1e6, window_ms=(hi-lo)/1e6, any_busy_fraction=cluster/(hi-lo),
                mean_node_busy_fraction=node_time/(hi-lo)/(4 if node == "cluster" else 1))


def landmarks(path):
    run = read(path/"run.json")
    events = defaultdict(dict)
    with gzip.open(path/"events.jsonl.gz", "rt") as f:
        for line in f:
            event = json.loads(line)
            e = event["event"]
            if e["kind"] == "verified" and 9 <= e["height"] <= 68:
                events[e["height"]].setdefault(event["node"], e["mono_ns"])
    check(len(events) == 60 and all(len(v) == 4 for v in events.values()), "incomplete observed trial")
    finished = {h: sorted(nodes.values())[2] for h, nodes in events.items()}
    schedule = {a["height"]: a["scheduled_ns"] for a in read(path/"arrivals.json")}
    start, horizon = run["start_ns"], run["horizon_ns"]
    check(start == schedule[9], "start does not match H9 release")
    latencies = sorted((finished[h] - schedule[h]) / 1e6 for h in finished)
    return (start, horizon, finished[68]), dict(scheduled_to_verified_p95_ms=latencies[56],
                third_verified_elapsed_ms=(finished[68] - start)/1e6,
                complete_at_horizon=sum(t <= horizon for t in finished.values()))


def clock(run, values, next_launch=None):
    anchors = list(run["clock_anchors"])
    check([p["phase"] for p in anchors] == ["validators_launched", "before_shutdown"], "missing anchors")
    def midpoint(p):
        return (p["mono_before_ns"] + p["mono_after_ns"])//2
    left, right = anchors
    exceeded = max(values) > midpoint(right)
    if exceeded:
        check(next_launch is not None and next_launch["phase"] == "validators_launched", "unbracketed trial end")
        anchors.append(next_launch)
    stamps = [(midpoint(p), p["unix_ns"]) for p in anchors]
    converted = []
    for value in values:
        bracket = [(a, b) for a, b in zip(stamps, stamps[1:]) if a[0] <= value <= b[0]]
        check(len(bracket) >= 1, "unbracketed measurement")
        (x, u), (y, v) = bracket[0]
        check(x < y and u < v, "nonmonotonic clock anchors")
        converted.append((u*(y-value) + v*(value-x))//(y-x))
    return converted, dict(realtime_offset_change_ns=(right["unix_ns"]-midpoint(right))-
                            (left["unix_ns"]-midpoint(left)),
                            horizon_after_shutdown_signal_ms=max(0, run["horizon_ns"]-midpoint(right))/1e6,
                            horizon_after_process_exit_ms=max(0, run["horizon_ns"]-run["end_ns"])/1e6,
                            shared_next_trial_clock_anchor=exceeded,
                            max_anchor_bracket_ns=max(p["mono_after_ns"]-p["mono_before_ns"] for p in anchors))


def validate_case(arm, root, primary, results, source):
    path = root/arm
    run = read(path/"run.json")
    controls = primary/f"911-{arm}-stock"
    control = read(controls/"run.json")
    check(all(run[k] == control[k] for k in ("binary_sha256", "library_sha256", "affinity", "input",
              "offered_blocks_s", "prelude", "mode", "restart", "network_delay")), "changed traced comparator")
    check(run["public_keys_sha256"] != control["public_keys_sha256"], "reused roster")
    facts = run["validator_processes"]
    check(len({v["pid"] for v in facts}) == 4 and {v["node"] for v in facts} == set(range(4)), "process map")
    for v in facts:
        check(v["tracer_pid"] > 0 and (path/"trace"/f"sync.{v['node']}.{v['pid']}").is_file()
              and v["exe"] == run["argv"][2], "trace/PID mismatch")
    calls, threads = read_calls(path/"trace")
    values, tc = landmarks(path)
    _, uc = landmarks(controls)
    (lo, horizon, done), meta = clock(run, values, read(root/"C/run.json")["clock_anchors"][0] if arm == "B" else None)
    meta.update(threads=threads, all_successful_calls=sum(x[4] for x in calls),
                all_failed_calls=sum(not x[4] for x in calls), traced=tc, untraced=uc)
    check(meta == source[arm], f"control comparison {arm}")
    comparisons = 0
    for window, hi in (("offered", horizon), ("through_third_verified_h68", done)):
        for node in ("0", "1", "2", "3", "cluster"):
            for method in ("both", "fsync", "fdatasync"):
                expected = duration_metrics(calls, lo, hi, node, method)
                actual = results[arm, window, node, method]
                for key, v in expected.items():
                    ok = actual[key] == "" if v is None else math.isclose(float(actual[key]), v, abs_tol=1e-10)
                    check(ok, f"disagreement at {arm}/{window}/{node}/{method}/{key}")
                    comparisons += 1
    return dict(verified_fields=comparisons, traced=tc, untraced=uc, clock_and_calls=meta)


def self_test():
    v = [(0, "fsync", 0, 12, True), (0, "fsync", 11, 16, True), (1, "fdatasync", 12, 22, True),
         (2, "fsync", 17, 18, False), (3, "fsync", 20, 30, True)]
    r = duration_metrics(v, 10, 20, "cluster", "both")
    check((r["calls"], r["errors"], r["p50_us"], r["p95_us"]) == (3, 1, .005, .01), "entry test")
    check(r["clipped_sum_ms"] == 15/1e6 and r["busy_node_ms"] == 14/1e6 and r["any_busy_ms"] == 10/1e6,
          "window crossing, concurrent calls or union test")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("traced", type=Path)
    p.add_argument("primary", type=Path)
    p.add_argument("summary", type=Path)
    p.add_argument("output", type=Path)
    a = p.parse_args()
    self_test()
    with (a.summary/"syscalls.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    results = {(r["arm"], r["window"], r["node"], r["method"]): r for r in rows}
    check(len(results) == len(rows) == 60, "missing or duplicate reported case")
    source = read(a.summary/"controls.json")
    out = {arm: validate_case(arm, a.traced, a.primary, results, source) for arm in "BC"}
    a.output.write_text(json.dumps(out, indent=2) + "\n")


if __name__ == "__main__":
    main()
