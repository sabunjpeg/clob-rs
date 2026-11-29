"""Reduce successful fsync/fdatasync calls and unions of clipped syscall intervals."""
import argparse
import csv
import gzip
import json
import math
from pathlib import Path
import re

CALL = re.compile(r"(\d+\.\d{6}) (fsync|fdatasync)\((\d+)\)\s+= (.+?)\s+<(\d+\.\d{6})>")
SIGNAL = re.compile(r"\d+\.\d{6} (?:--- SIG.* ---|\+\+\+ .* \+\+\+)")
NODES = range(4)


def ns(ts):
    sec, micro = ts.split(".")
    return int(sec)*10**9 + int(micro)*1000


def rank(values, quantile):
    seq = sorted(values)
    return seq[math.ceil(quantile*len(seq))-1] if seq else None


def union(spans):
    total = 0
    end = 0
    for a, b in sorted(spans):
        total += max(0, b-max(a,end))
        end = max(end,b)
    return total


def trace(directory):
    calls = []
    threads = [0]*4
    for f in sorted((directory/"trace").iterdir()):
        name = re.fullmatch(r"sync\.([0-3])\.(\d+)", f.name)
        if not name:
            raise ValueError(f"unexpected trace name {f}")
        node, tid = map(int, name.groups())
        threads[node] += 1
        for line in f.read_text().splitlines():
            match = CALL.fullmatch(line)
            if not match:
                if SIGNAL.fullmatch(line) or not line:
                    continue
                raise ValueError(f"unclassified strace line {f.name}: {line!r}")
            start, syscall, fd, result, duration = match.groups()
            a, d = ns(start), ns(duration)
            calls.append((node, tid, syscall, a, a+d, result))
    if not all(threads):
        raise ValueError("missing a traced validator")
    return calls, threads


def verified(d):
    seen = {}
    with gzip.open(d/"events.jsonl.gz","rt") as f:
        for raw in f:
            row = json.loads(raw)
            event = row["event"]
            if event["kind"] == "verified" and 9 <= event["height"] <= 68:
                seen.setdefault(event["height"],{}).setdefault(row["node"], event["mono_ns"])
    if sorted(seen)!=list(range(9,69)) or any(set(v)!=set(NODES) for v in seen.values()):
        raise ValueError("missing verified fill-height prefix")
    return {h:sorted(v.values())[2] for h,v in seen.items()}


def elapsed(d):
    run = json.loads((d/"run.json").read_bytes())
    if (run["status"] != "complete" or run["input"]["seed"] != 911 or run["prelude"] != 8
            or run["offered_blocks_s"] != 4.92 or run["restart"] or run["network_delay"] != "50ms"):
        raise ValueError("unexpected run")
    done = verified(d)
    arrivals = {v["height"]:v["scheduled_ns"] for v in json.loads((d/"arrivals.json").read_bytes())}
    return dict(scheduled_to_verified_p95_ms=rank([done[h]-arrivals[h] for h in done], .95)/1e6,
                third_verified_elapsed_ms=(done[68]-run["start_ns"])/1e6,
                complete_at_horizon=sum(stamp<=run["horizon_ns"] for stamp in done.values()))


def reduce(directory, following=None):
    run = json.loads((directory/"run.json").read_bytes())
    primary = run["clock_anchors"]
    left, right = primary[:2]
    samples = list(primary)
    if following is not None and run["horizon_ns"] > primary[-1]["mono_after_ns"]:
        # A fully drained B process can terminate before its final reserved offer interval ends.
        samples.extend(json.loads((following/"run.json").read_bytes())["clock_anchors"])
    def midpoint(v):
        return (v["mono_before_ns"]+v["mono_after_ns"])//2
    a, b = midpoint(left), midpoint(right)
    def wall(m):
        for lo, hi in zip(samples, samples[1:]):
            beg, end = midpoint(lo), midpoint(hi)
            if beg<=m<=end:
                return lo["unix_ns"] + (m-beg)*(hi["unix_ns"]-lo["unix_ns"])//(end-beg)
        raise ValueError("clock boundary outside sampled anchors")
    start, horizon = wall(run["start_ns"]), wall(run["horizon_ns"])
    stop = wall(verified(directory)[68])
    calls, threads = trace(directory)
    rows = []
    for window,end in (("offered",horizon),("through_third_verified_h68",stop)):
        for node in [*NODES, "cluster"]:
            view = [r for r in calls if node=="cluster" or r[0]==node]
            for method in ("fsync","fdatasync","both"):
                items = [r for r in view if method=="both" or r[2]==method]
                entered = [r for r in items if start<=r[3]<end]
                successful = [r[4]-r[3] for r in entered if r[5]=="0"]
                clipped = [(n,max(start,t),min(end,u)) for n,_,_,t,u,result in items
                           if result=="0" and t<end and u>start]
                spans = [(i,j) for _,i,j in clipped]
                busy_by_node = sum(union([(i,j) for n,i,j in clipped if n==k]) for k in NODES)
                wall_union = union(spans)
                rows.append(dict(arm=run["implementation"],window=window,node=node,method=method,
                    calls=len(entered),errors=sum(r[5]!="0" for r in entered),
                    p50_us=(rank(successful,.50)/1000 if successful else None),
                    p95_us=(rank(successful,.95)/1000 if successful else None),
                    sum_entered_ms=sum(successful)/1e6,clipped_sum_ms=sum(j-i for i,j in spans)/1e6,
                    busy_node_ms=busy_by_node/1e6,any_busy_ms=wall_union/1e6,window_ms=(end-start)/1e6,
                    any_busy_fraction=wall_union/(end-start),
                    mean_node_busy_fraction=busy_by_node/((end-start)*(4 if node=="cluster" else 1))))
    return rows, dict(threads=threads,all_successful_calls=sum(c[5]=="0" for c in calls),
                      all_failed_calls=sum(c[5]!="0" for c in calls),
                      realtime_offset_change_ns=(right["unix_ns"]-b)-(left["unix_ns"]-a),
                      max_anchor_bracket_ns=max(x["mono_after_ns"]-x["mono_before_ns"] for x in samples),
                      horizon_after_shutdown_signal_ms=max(0,run["horizon_ns"]-b)/1e6,
                      horizon_after_process_exit_ms=max(0,run["horizon_ns"]-run["end_ns"])/1e6,
                      shared_next_trial_clock_anchor=len(samples)>len(primary))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("traced",type=Path,help="parent of B and C")
    p.add_argument("controls",type=Path,help="primary data containing 911-B-stock and 911-C-stock")
    p.add_argument("out",type=Path)
    args=p.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    table, meta = [], {}
    for arm in ("B","C"):
        d, control = args.traced/arm, args.controls/f"911-{arm}-stock"
        rows, info = reduce(d, args.traced/"C" if arm=="B" else None)
        table.extend(rows)
        trial = json.loads((d/"run.json").read_bytes())
        base = json.loads((control/"run.json").read_bytes())
        if any(trial[k]!=base[k] for k in ("input","binary_sha256","library_sha256","affinity","cpu_max",
            "mode","prelude","offered_blocks_s","network_delay","worker_delay_us","restart")):
            raise ValueError("untraced comparator differs")
        if trial["public_keys_sha256"] == base["public_keys_sha256"]:
            raise ValueError("roster was reused")
        info.update(traced=elapsed(d),untraced=elapsed(control))
        meta[arm] = info
    with (args.out/"syscalls.csv").open("x",newline="") as f:
        w = csv.DictWriter(f,fieldnames=list(table[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(table)
    (args.out/"controls.json").write_text(json.dumps(meta,indent=2)+"\n")


if __name__=="__main__":
    main()
