"""Summarize whole host-profile sampling intervals from a declared clock window."""
import argparse
from collections import defaultdict
import json
import gzip
from pathlib import Path
import re


def require(ok, message):
    if not ok:
        raise ValueError(message)


def combine(target, values):
    for key, item in values.items():
        require(set(item) == {"count", "total_ns", "max_ns"}, f"unknown statistic fields for {key}")
        n, total, peak = item["count"], item["total_ns"], item["max_ns"]
        require(all(type(x) is int for x in (n, total, peak)) and n > 0 and 0 <= peak <= total <= n*peak,
                f"invalid duration statistics for {key}")
        out = target.setdefault(key, dict(count=0, total_ns=0, max_ns=0))
        out["count"] += n
        out["total_ns"] += total
        out["max_ns"] = max(out["max_ns"], peak)


def report_window(report, window):
    if report is None:
        require(window == "all", "a trial report is needed for a scheduled window")
        return 0, float("inf")
    run = json.loads(report.read_bytes())
    require(run["status"] == "complete", "incomplete trial")
    if window == "offered":
        return run["start_ns"], run["horizon_ns"]
    if window == "drained":
        return run["start_ns"], run["end_ns"]
    if window == "service":
        # Follow the attribution protocol's third local validator at H12 and H40.
        stamps = {12: {}, 40: {}}
        with gzip.open(report.parent / "events.jsonl.gz", "rt") as events:
            for line in events:
                observation = json.loads(line)
                e = observation["event"]
                if e["kind"] == "verified" and e["height"] in stamps:
                    stamps[e["height"]].setdefault(observation["node"], e["mono_ns"])
        require(all(len(x)==4 for x in stamps.values()), "missing verified service-window endpoints")
        return tuple(sorted(stamps[h].values())[2] for h in (12,40))
    return 0, float("inf")


def summarize(directory, report=None, window="all"):
    lo, hi = report_window(report, window)
    require(lo < hi, "empty controller window")
    by_node = defaultdict(list)
    tails = {}
    for path in sorted(directory.glob("node*-*.jsonl")):
        m = re.fullmatch(r"node([0-3])-(\d+)\.jsonl", path.name)
        require(m is not None, f"unexpected profile filename {path.name}")
        node, pid = map(int, m.groups())
        raw = path.read_bytes()
        end = raw.rfind(b"\n") + 1
        tails[path.name] = len(raw) - end
        previous = None
        for line in raw[:end].splitlines():
            row = json.loads(line)
            require(row["schema"] == 1 and row["node"] == node and row["pid"] == pid, "profile identity")
            start, finish = row["start_ns"], row["end_ns"]
            require(start < finish and (previous is None or start == previous), "nonconsecutive intervals")
            require(type(row["process_cpu_ns"]) is int and row["process_cpu_ns"] >= 0, "invalid CPU clock")
            previous = finish
            if start >= lo and finish <= hi:
                by_node[node].append(row)
    require(set(by_node) == {0,1,2,3}, "window must contain completed intervals on all four validators")
    cluster = {}
    results = []
    for node, rows in sorted(by_node.items()):
        rows.sort(key=lambda r: r["start_ns"])
        require(all(a["end_ns"] <= b["start_ns"] for a,b in zip(rows, rows[1:])), "overlapping process lives")
        wall = sum(row["end_ns"]-row["start_ns"] for row in rows)
        cpu = sum(row["process_cpu_ns"] for row in rows)
        totals = {}
        for group in ("operations","timer_scheduled_delay","timer_fire_lateness"):
            totals[group] = {}
            for row in rows:
                combine(totals[group], row[group])
            combine(cluster.setdefault(group, {}), totals[group])
        last = rows[-1]
        results.append(dict(node=node, pids=sorted({row["pid"] for row in rows}), intervals=len(rows),
                            first_ns=rows[0]["start_ns"], last_ns=last["end_ns"], covered_ns=wall,
                            cpu_ns=cpu, cpu_cores=cpu/wall, last_round=last["round"],
                            last_ready_after_timer_start_ms=last["ready_after_timer_start_ms"], **totals))
    summed_wall = sum(r["covered_ns"] for r in results)
    by_op = cluster["operations"]
    times = {label: op["total_ns"] for label,op in by_op.items()}
    exclusive = {"wal_input":times.get("wal_input",0), "wal_encoding":times.get("encode_wal_input",0),
                 "state_update":sum(t for k,t in times.items() if k.startswith("update_")),
                 "publish":times.get("publish",0), "ledger":times.get("ledger_commit",0)+times.get("ledger_fetch",0),
                 "native_commit":times.get("application_commit",0), "udp_poll":times.get("udp_poll",0),
                 "proposal":times.get("prepare_proposal",0)+times.get("proposal_unavailable",0),
                 "idle_sleep":times.get("idle_no_proposal",0)+times.get("idle_pending_proposal",0)}
    measured = sum(exclusive.values())
    require(measured <= summed_wall, "exclusive operation time exceeds sampled wall time")
    exclusive["other"] = summed_wall-measured
    return dict(schema=1,window=window,start_ns=lo if window!="all" else None,
                end_ns=hi if window!="all" else None,complete_intervals=sum(r["intervals"] for r in results),
                node_wall_ns=summed_wall,cluster_cpu_cores=sum(r["cpu_cores"] for r in results),
                whole_interval_node_coverage=(summed_wall/(4*(hi-lo)) if window!="all" else None),
                exclusive_node_wall_fraction={k:v/summed_wall for k,v in exclusive.items()},
                idle_with_vote_timer_node_wall_fraction=times.get("idle_with_vote_timer",0)/summed_wall,
                incomplete_final_bytes_by_file=tails,nodes=results,totals=cluster)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    parser.add_argument("--report",type=Path, help="run.json from the same timed trial")
    parser.add_argument("--window",choices=("all","offered","drained","service"),default="all")
    args=parser.parse_args()
    print(json.dumps(summarize(args.directory,args.report,args.window),indent=2,sort_keys=True))
