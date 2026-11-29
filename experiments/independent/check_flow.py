"""Independently recompute RQ2 finite-window endpoints from event timestamps."""
import argparse
import gzip
import json
from collections import Counter
from fractions import Fraction
from pathlib import Path


def rows(directory):
    manifest = json.loads((directory / "manifest.json").read_bytes())
    if manifest["status"] != "complete":
        raise ValueError("incomplete sweep")
    path = directory / "observations.jsonl"
    payload = path.read_bytes() if path.exists() else gzip.decompress((directory / "observations.jsonl.gz").read_bytes())
    result = {}
    for line in payload.splitlines():
        row = json.loads(line)
        if row["status"] != "complete":
            raise ValueError("incomplete observation")
        key = (row["scenario"], row["seed"], row["method"], row["workers"], row["offered_commands_per_s"])
        if key in result:
            raise ValueError("duplicate seed/method/rate")
        result[key] = row
    methods = [("seq", 1), ("static", 4), ("occ", 4), ("dag", 4)]
    seeds = [41, 43, 47, 53, 59, 61]
    expected = {(scenario, seed, method, workers, rate)
                for scenario, rates in manifest["offered_commands_per_s"].items()
                for rate in rates for method, workers in methods for seed in seeds}
    if len(expected) != manifest["planned_rows"] or expected != result.keys():
        raise ValueError("incomplete finite-window grid")
    return result


def endpoints(row):
    window = row["window"]
    events = window["events"]
    total = row["counts"]["commands"]
    rate = row["offered_commands_per_s"]
    horizon = total * 10**9 // rate
    if horizon != window["horizon_ns"]:
        raise ValueError("horizon mismatch")
    changes = Counter()
    admitted = completed = scheduled_count = 0
    last_completed = last_sent = 0
    latencies = []
    latenesses = []
    for e in events:
        scheduled, sent, start, done = (e[key] for key in ("scheduled_ns", "submitted_ns", "service_start_ns", "completed_ns"))
        n = e["commands"]
        if (n <= 0 or scheduled != scheduled_count * 10**9 // rate or
                not scheduled <= sent <= start <= done or last_completed > start or last_sent > sent):
            raise ValueError("invalid or overlapping service event")
        changes[sent] += n
        changes[done] -= n
        admitted += n * (sent <= horizon)
        completed += n * (done <= horizon)
        scheduled_count += n
        last_completed = done
        last_sent = sent
        latencies.append(done - scheduled)
        latenesses.append(sent - scheduled)
    if len(events) == 0 or scheduled_count != total or sum(changes.values()) != 0:
        raise ValueError("incomplete drain")
    q = horizon // 4
    # Reconstruct the number actually queued or in service at every change.
    def workload_integral(start, end):
        previous = start
        pending = 0
        area = 0
        for t, change in sorted(changes.items()):
            if t < start:
                pending += change
                continue
            if t >= end:
                break
            area += pending * (t - previous)
            previous = t
            pending += change
        return Fraction(area + pending * (end - previous), end - start)
    first, last = workload_integral(0, q), workload_integral(horizon - q, horizon)
    p95 = sorted(latencies)[(95 * len(latencies) + 99) // 100 - 1]
    tolerance = max(e["commands"] for e in events)
    return {"events": len(events), "admitted_by_horizon": admitted, "completed_by_horizon": completed,
            "unfinished_at_horizon": total - completed, "drained_after_horizon_ns": max(0, last_completed - horizon),
            "max_submit_lateness_ns": max(latenesses), "p95_scheduled_to_completion_ns": p95,
            "mean_uncompleted_first_quarter": float(first), "mean_uncompleted_last_quarter": float(last),
            "backlog_tolerance_commands": tolerance,
            "passes_finite_window": 100 * completed >= 99 * total and p95 <= 20_000_000 and last <= first+tolerance}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("primary", type=Path)
    p.add_argument("replication", type=Path)
    args = p.parse_args()
    original = rows(args.primary)
    reproduction = rows(args.replication)
    if not original.keys() == reproduction.keys():
        raise ValueError("different scenario/seed/method/rate grid")
    groups = {}
    consistent = 0
    for key in sorted(original):
        a, b = original[key], reproduction[key]
        for name in ["trace_sha256", "initial_state_sha256", "receipts_sha256", "state_sha256", "counts"]:
            if a[name] != b[name]:
                raise ValueError(f"semantic mismatch in {key}: {name}")
        flags = []
        for r in (a, b):
            reconstructed = endpoints(r)
            if reconstructed != r["summary"]:
                raise ValueError(f"independent reconstruction differs for {key}")
            flags.append(reconstructed["passes_finite_window"])
        consistent += int(flags[0] == flags[1])
        scenario, seed, method, workers, rate = key
        group = groups.setdefault((scenario, method, workers, rate),[0,0,0,0])
        for idx, flag in enumerate(flags):
            group[idx] += flag
        group[2] += flags[0] == flags[1]
        group[3] += 1
    cells = [{"scenario":s,"method":m,"workers":w,"offered_commands_per_s":r,
              "seeds":v[3],"primary_passes":v[0],"replication_passes":v[1],"same_outcome":v[2]}
             for (s,m,w,r),v in groups.items()]
    print(json.dumps({"verified_rows_per_sweep":len(original),"agreements_on_threshold":consistent,"cells":cells},indent=2))


if __name__ == "__main__":
    main()
