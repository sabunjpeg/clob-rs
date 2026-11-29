"""Reduce public four-validator events to explicitly clocked, per-trial measures."""
import argparse
import gzip
import json
import math
from pathlib import Path



def quantile(values, probability):
    ordered = sorted(values)
    return ordered[math.ceil(probability * len(ordered)) - 1]


def distribution(values):
    ordered = sorted(values)
    return {f"p{q}": ordered[math.ceil(q * len(ordered) / 100) - 1] for q in (50, 95, 99)}


def backlog_curve(intervals, begin, end):
    """Time-average and peak of in-flight intervals on a half-open window."""
    if end <= begin:
        raise ValueError("empty observation window")
    edges = {}
    for start, finish in intervals:
        left, right = max(begin, start), min(end, finish)
        if left < right:
            edges[left] = edges.get(left, 0) + 1
            edges[right] = edges.get(right, 0) - 1
    active = peak = area = 0
    last = begin
    for t, delta in sorted(edges.items()):
        area += (t - last) * active
        active += delta
        peak = max(peak, active)
        last = t
    return {"mean": area / (end - begin), "peak": peak}


def analyze(path):
    get = lambda name: json.loads((path / name).read_bytes())
    run = get("run.json")
    if run["status"] != "complete":
        raise ValueError(f"Incomplete trial at {path}")
    n, warm, size = run["input"]["heights"], run["prelude"], run["input"]["batch_size"]
    start, end = run["start_ns"], run["horizon_ns"]
    steady = start + (end - start) // 4
    cohort = range(warm + 1, n + 1)
    arrivals = {r["height"]:r for r in get("arrivals.json")}
    observed = {(r["kind"], r["height"]):r["observed_ns"] for r in get("quorum.json")}
    events, vote_counts, max_pending = {}, [0, 0], 0
    restored_events = []
    relaunched = run["fault"][1]["mono_ns"] if run["fault"] else None
    with gzip.open(path / "events.jsonl.gz", "rt") as stream:
        for line in stream:
            item = json.loads(line)
            e, node = item["event"], item["node"]
            kind, h = e["kind"], e["height"]
            if node == 3 and relaunched is not None and e["mono_ns"] >= relaunched:
                restored_events.append(e)
            if kind in ("ordered", "executed", "verified"):
                events.setdefault((kind, h), {}).setdefault(node, e["mono_ns"])
            if kind == "admitted":
                max_pending = max(max_pending, e["outstanding"])
            if kind == "vote_dispatch" and h in cohort:
                vote_counts[0] += 1
                vote_counts[1] += e["executed_height"] < h
    if max_pending > 3 or (run["mode"] == "gated" and vote_counts[1]):
        raise ValueError("Observed application timing invariant failed")
    quorum = {key:sorted(by_node.values())[2] for key,by_node in events.items() if len(by_node)>=3}
    kinds = ("ordered", "executed", "verified")
    latencies = {}
    stage = {}
    for kind in kinds:
        stage[kind] = [quorum[kind,h] - arrivals[h]["scheduled_ns"] for h in cohort]
        if min(stage[kind]) < 0:
            raise ValueError("Completion before scheduled release")
        latencies[kind] = distribution(v / 1e6 for v in stage[kind])
    latencies["verified_observed"] = distribution(
        (observed["verified",h] - arrivals[h]["scheduled_ns"]) / 1e6 for h in cohort)
    issued = [(arrivals[h]["scheduled_ns"], quorum["verified",h]) for h in range(1,n+1)]
    first = backlog_curve(issued, start, steady)
    last = backlog_curve(issued, end - (steady-start), end)
    local = [backlog_curve(
        [(events["ordered",h][node],events["executed",h][node]) for h in range(1,n+1)],
        start,end) for node in range(4)]
    observed_rate = sum(steady <= quorum["verified",h] < end for h in range(1,n+1)) / ((end-steady)/1e9)
    lag_ms = [max(arrivals[h]["delivered_ns"])-arrivals[h]["scheduled_ns"] for h in cohort]
    in_time = sum(lag<=1e9 for lag in lag_ms) / len(lag_ms)
    offered = run["offered_blocks_s"]
    sustainable = (not run["restart"] and in_time >= .99 and observed_rate >= .95*offered
                   and last["mean"]-first["mean"] <= max(3,.02*len(cohort)))
    recovery = None
    if run["fault"]:
        restarted = run["fault"][1]["mono_ns"]
        # Time until the returning replica catches up to the quorum height at restart.
        at_restart = max([h for h in range(1,n+1) if quorum["verified",h] <= restarted],default=0)
        known_at_stop = at_restart == 0 or events["verified",at_restart][3] < run["fault"][0]["mono_ns"]
        ready = next(e["mono_ns"] for e in restored_events if e["kind"] == "ready")
        matching = next((e["mono_ns"] for e in restored_events
                         if e["kind"] == "verified" and e["height"] >= at_restart), None)
        if matching is None:
            raise ValueError("No post-relaunch observation confirms target")
        caught = max(ready, matching)
        recovery = {"height_known_before_stop":known_at_stop, "relaunch_to_ready_ms":(ready-restarted)/1e6,"quorum_verified_h_at_restart":at_restart,
                    "node3_catch_up_ms":(caught-restarted)/1e6,
                    "outage_s":(restarted-run["fault"][0]["mono_ns"])/1e9}
    return dict(mode=run["mode"],seed=run["input"]["seed"],batch_size=size,body_count=len(cohort),
                offered_blocks_s=offered,offered_commands_s=offered*size,
                verified_commands_s=observed_rate*size,verified_fills_s=observed_rate*size/2,
                measured_seconds=(end-start)/1e9,verified_service_fraction=observed_rate/offered,
                scheduled_to_quorum_ms=latencies, release_all_4_p99_ms=quantile(lag_ms,.99)/1e6,
                fraction_released_within_1s=in_time,first_quarter_pending=first,last_quarter_pending=last,
                node_ordered_unexecuted=local, max_admitted_unexecuted=max_pending,
                votes=vote_counts[0],votes_before_current_execution=vote_counts[1],
                drain_ms=max(0,quorum["verified",n]-end)/1e6,sustainable_over_trial=sustainable,
                recovery=recovery)


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trials",type=Path,nargs="+")
    args=parser.parse_args()
    print(json.dumps([analyze(path) for path in args.trials],indent=2))
