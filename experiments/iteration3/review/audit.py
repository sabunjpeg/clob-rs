"""Reconstruct application commitments, verify signed checkpoints, and audit vote chronology."""
import argparse
from collections import defaultdict
import functools
import gzip
import hashlib
import itertools
import json
import math
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"experiments/consensus"))
import verify_trial as offline

CASES=[(32,0),(256,0),(1024,0),(32,12),(32,30)]
SEEDS=[809,811,821]
MODES=["gated","overlap"]


def quantiles(values):
    ordered=sorted(values)
    return {f"p{p}":ordered[math.ceil(p*len(values)/100)-1] for p in (50,95,99)} if ordered else {}


def chronology(directory, report):
    warm, last=report["prelude"],report["input"]["heights"]
    admitted, executed, votes={}, {}, defaultdict(list)
    with gzip.open(directory/"events.jsonl.gz","rt") as file:
        for line in file:
            row=json.loads(line)
            e,node=row["event"],row["node"]
            height,kind=e["height"],e["kind"]
            if not warm<height<=last:continue
            key=node,height
            if kind=="vote_dispatch":
                votes[key].append((e["mono_ns"],e["executed_height"]))
            elif kind=="executed":
                executed.setdefault(key,e["mono_ns"])
            elif kind=="admitted":
                admitted.setdefault(key,e["mono_ns"])
    expected=set(itertools.product(range(4),range(warm+1,last+1)))
    if set(admitted)!=expected or set(executed)!=expected:
        raise ValueError("incomplete local execution chronology")
    waits={key:executed[key]-admitted[key] for key in expected}
    if min(waits.values())<report["worker_delay_us"]*1000:
        raise ValueError("admitted-to-executed interval below injected wait")
    per_node=[]
    for node in range(4):
        leads=[];early=0
        for (i,h),samples in votes.items():
            if i!=node:continue
            for stamp,frontier in samples:
                delta=executed[i,h]-stamp
                if (delta>0)!=(frontier<h):
                    raise ValueError("vote clock disagrees with reported executed height")
                leads.append(delta/1e6)
                early+=delta>0
        if report["mode"]=="gated" and early:raise ValueError("gated vote preceded current execution")
        per_node.append(dict(node=node,votes=len(leads),early=early,signed_vote_lead_ms=quantiles(leads),
                             admitted_to_executed_ms=quantiles([n/1e6 for (i,h),n in waits.items() if i==node])))
    return per_node


def partial(directory, inputs, r, binary):
    """Retain the signed progress of a timeout without assigning a measured rate."""
    manifest=(inputs/"manifest.json").read_bytes()
    if hashlib.sha256(manifest).hexdigest()!=r["input"]["manifest_sha256"]:
        raise ValueError("partial trial input digest")
    chain=offline.expected_chain(inputs,156,body_directory="bodies")
    logs=[[] for _ in range(4)]
    with gzip.open(directory/"events.jsonl.gz","rt") as stream:
        for line in stream:
            row=json.loads(line);logs[row["node"]].append(row["event"])
    heights=[max((e["height"] for e in log if e["kind"]=="verified"),default=0) for log in logs]
    # No verified event implies no measurement claim at genesis or any data height.
    # The durable database may be below D before its first delayed confirmation.
    targets=[h if h>0 else -offline.DELAY for h in heights]
    nodes,count,roster=offline.verify_qcs(directory,chain,targets,binary)
    arrivals=json.loads((directory/"arrivals.json").read_bytes())
    for i,log in enumerate(logs):
        offline.check_events(log,chain,heights[i])
        offline.check_dispatch(log,chain,r["mode"],offline.delivery_floors(arrivals,i))
    if roster!=r["public_keys_sha256"]:raise ValueError("partial roster mismatch")
    return dict(status="failed",error=r["error"],source=r["driver_sha"],public_roster_sha256=roster,
                distinct_signatures=count,commitment_cursors=[v["commit_height"] for v in nodes],
                local_verified_heights=heights,released=len(arrivals))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("panel",choices=["primary","repeat","holdout"])
    for a in ("raw","inputs","bls","out"):p.add_argument(a,type=Path)
    p.add_argument("--witnesses",type=Path,help="fresh directory for all full signed replay records")
    args=p.parse_args()
    if args.witnesses:args.witnesses.mkdir(parents=True,exist_ok=False)
    plan=json.loads((args.raw/"plan.json").read_bytes())
    expected={(s,b,d,m) for s in SEEDS for b,d in CASES for m in MODES}
    if args.panel=="holdout":expected={(827,b,d,m) for b,d in [(1024,0),(32,30)] for m in MODES}
    if (plan["panel"]!=args.panel or plan["rate"]!=49.5 or plan["prelude"]!=16 or plan["measured_heights"]!=128
        or plan["order_seed"]!={"primary":3559,"repeat":3581,"holdout":3607}[args.panel]):raise ValueError("wrong plan")
    seen=set(); report=[]
    # The input directory is immutable throughout this offline replay; reuse the
    # independent reconstruction of the identical input shared by multiple modes.
    offline.expected_chain=functools.cache(offline.expected_chain)
    for case in plan["trials"]:
        key=case["seed"],case["batch_size"],case["sleep_ms"],case["mode"]
        if key in seen:raise ValueError(("duplicate",key))
        seen.add(key)
        directory=args.raw/case["key"]
        r=json.loads((directory/"run.json").read_bytes())
        if (r["status"] not in ("complete","failed") or r["input"]!=plan["inputs"][case["input"]] or r["mode"]!=key[3]
                or r["worker_delay_us"]!=1000*key[2] or (r["input"]["seed"],r["input"]["batch_size"])!=key[:2]
                or r["input"]["heights"]!=144 or r["offered_blocks_s"]!=49.5 or r["prelude"]!=16
                or r["driver_dirty"] or r["affinity"]!=[0,1,2,3] or r["cpu_max"]!="400000 100000"):
            raise ValueError(("wrong experiment parameters",key))
        if r["status"]=="failed":
            report.append(dict(key=case["key"],**partial(directory,args.inputs/case["input"],r,args.bls.resolve())))
            continue
        audited=offline.verify(directory,args.inputs/case["input"],args.bls.resolve())
        if args.witnesses:
            (args.witnesses/(case["key"]+".json")).write_text(json.dumps(audited,indent=2)+"\n")
        if (audited["confirmed_commands"]!=144*key[1] or 2*audited["confirmed_fills"]!=audited["confirmed_commands"]
                or min(n["commit_height"] for n in audited["nodes"])<147):
            raise ValueError(("incomplete economic or signed coverage",key))
        report.append(dict(key=case["key"],status="complete",source=r["driver_sha"],binary_sha256=r["binary_sha256"],
                           library_sha256=r["library_sha256"],public_roster_sha256=audited["public_roster_sha256"],
                           confirmed_commands=audited["confirmed_commands"],confirmed_fills=audited["confirmed_fills"],
                           distinct_signatures=audited["distinct_aggregate_signatures_verified"],
                           commitment_cursors=[n["commit_height"] for n in audited["nodes"]],
                           native_counts=chronology(directory,r),quorum=audited["observation_metrics"]))
    if seen!=expected or len({r["public_roster_sha256"] for r in report})!=len(report):
        raise ValueError("missing grid cells or repeated signers")
    with args.out.open("x") as out:json.dump(dict(panel=args.panel,rows=report),out,indent=2);out.write("\n")
if __name__=="__main__":
    main()
