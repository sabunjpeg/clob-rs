"""Independently reconstruct the two local/observer clocks and finite-window coverage."""
import argparse
from collections import defaultdict
import gzip
import hashlib
import itertools
import json
import math
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"experiments/consensus"))
from verify_delayed import expected_chain


def summarize(directory, inputs, proof, trial):
    read=lambda p:json.loads(p.read_bytes())
    r=read(directory/"run.json")
    cfg=r["input"]
    n=cfg["heights"]
    chain=expected_chain(inputs,n+12,body_directory="bodies")
    roster=r["public_keys_sha256"]
    manifest=hashlib.sha256((inputs/"manifest.json").read_bytes()).hexdigest()
    if r["status"]!="complete" or r["mode"]!="overlap" or cfg!=read(inputs/"config.json") or cfg["manifest_sha256"]!=manifest:
        raise ValueError("incomplete trial or bad input")
    if r["offered_blocks_s"]!=trial["rate"] or trial["heights"]!=n or r["restart"]!=trial["restart"]:
        raise ValueError("changed frozen trial")
    if trial["arm"]=="B":
        assert proof["public_roster_sha256"]==roster and proof["input_sha256"]==manifest
        assert proof["declared_data_heights"]==n and all(v["commit_height"]>=n+3 for v in proof["nodes"])
    else:
        assert proof["roster_sha256"]==roster and proof["manifest_sha256"]==manifest
        assert proof["required"]==n and all(v["final_height"]>=n+3 for v in proof["nodes"])
    arrivals=read(directory/"arrivals.json");assert len(arrivals)==n
    at={v["height"]:v for v in arrivals}
    local=defaultdict(dict);observed=defaultdict(dict);votes=early=peak=0
    warm=r["prelude"];cohort=range(warm+1,n+1)
    fresh_ready=[];fresh_verified=[]
    restart_time=r["fault"][1]["mono_ns"] if r["restart"] else None
    for line in gzip.open(directory/"events.jsonl.gz","rt"):
        row=json.loads(line);e=row["event"];node=row["node"];k,h,t=e["kind"],e["height"],e["mono_ns"]
        if k=="vote_dispatch" and h in cohort:
            votes+=1;early+=int(e["executed_height"]<h)
        if k=="admitted":peak=max(peak,e["outstanding"])
        if restart_time is not None and node==3 and t>=restart_time:
            if k=="ready":fresh_ready.append(t)
            if k=="verified":fresh_verified.append((t,h))
        if k not in ("ordered","executed","verified"):continue
        if e["block_id"]!=chain[h]["block_id"] or t>row["observed_ns"]:raise ValueError("unmatched block or clock")
        if k!="ordered" and any(e[field]!=chain[h][field] for field in ("state_root","receipts_root","fills")):raise ValueError("unmatched execution")
        if k=="verified" and (e["anchor_height"]!=h+3 or e["anchor_id"]!=chain[h+3]["block_id"]):raise ValueError("unmatched delayed root")
        local[k,h].setdefault(node,t);observed[k,h].setdefault(node,row["observed_ns"])
    Q={k:sorted(v.values())[2] for k,v in local.items() if len(v)>=3}
    O={k:sorted(v.values())[2] for k,v in observed.items() if len(v)>=3}
    by_controller={(v["kind"],v["height"]):v["observed_ns"] for v in read(directory/"quorum.json")}
    assert O==by_controller and all(len(local[k,h])==4 for h in range(1,n+1) for k in ("ordered","executed","verified"))
    assert peak<=3 and all(chain[h]["fills"]==cfg["batch_size"]//2 for h in range(1,n+1))
    start,end=r["start_ns"],r["horizon_ns"];quarter=(end-start)//4;period=1e9/r["offered_blocks_s"]
    for h in cohort:
        v=at[h]
        assert v["scheduled_ns"]==start+round((h-warm-1)*period)
        assert v["scheduled_ns"]<=v["started_ns"]<=min(v["delivered_ns"]) and len(v["delivered_ns"])==4
    def nearest(series):
        v=sorted(series)
        return {f"p{i}":v[math.ceil(i*len(v)/100)-1] for i in (50,95,99)}
    stages={k:nearest((Q[k,h]-at[h]["scheduled_ns"])/1e6 for h in cohort) for k in ("ordered","executed","verified")}
    stages["observed_verified"]=nearest((O["verified",h]-at[h]["scheduled_ns"])/1e6 for h in cohort)
    def pending(lo,hi):
        return sum(max(0,min(hi,Q["verified",h])-max(lo,at[h]["scheduled_ns"])) for h in range(1,n+1))/(hi-lo)
    before=pending(start,start+quarter);after=pending(end-quarter,end)
    hz=sum(start+quarter<=Q["verified",h]<end for h in range(1,n+1))*1e9/(end-start-quarter)
    release=sum(max(at[h]["delivered_ns"])-at[h]["scheduled_ns"]<=1e9 for h in cohort)/len(cohort)
    passed=not r["restart"] and release>=.99 and hz>=.95*r["offered_blocks_s"] and after-before<=max(3,.02*len(cohort))
    recovery=None
    if restart_time is not None:
        stop=r["fault"][0]["mono_ns"]
        target=max((h for h in range(1,n+1) if Q["verified",h]<=restart_time),default=0)
        at_stop=max((h for h in range(1,n+1) if Q["verified",h]<=stop),default=0)
        caught=max(min(fresh_ready),min(t for t,h in fresh_verified if h>=target))
        recovery=dict(target=target,quorum_progress=target-at_stop,ready_ms=(min(fresh_ready)-restart_time)/1e6,
                      catchup_ms=(caught-restart_time)/1e6,already_known=target==0 or local["verified",target][3]<stop)
    return dict(arm=trial["arm"],seed=trial["seed"],rate=trial["rate"],restart=r["restart"],stages=stages,
                signed_roster_sha256=roster,manifest_sha256=manifest,consensus_driver=r["driver_sha"],
                verified_commands_s=hz*cfg["batch_size"],verified_fills_s=hz*cfg["batch_size"]/2,
                steady_verified_blocks_s=hz,release_within_one_second=release,first_pending=before,last_pending=after,
                passed=passed,drain_ms=max(0,Q["verified",n]-end)/1e6,peak_admitted_pending=peak,
                early_votes=early,votes=votes,measured_seconds=(end-start)/1e9,recovery=recovery)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("raw","inputs","proofs","out"):p.add_argument(name,type=Path)
    args=p.parse_args()
    plan=json.loads((args.raw/"plan.json").read_bytes())
    rates=sorted(set(v["rate"] for v in plan["trials"] if not v["restart"]))
    keys={(v["seed"],v["rate"],v["arm"],v["restart"]) for v in plan["trials"]}
    assert plan["panel"]=="repeat" and len(rates)==3 and len(plan["trials"])==8
    assert keys=={(937,r,a,False) for r,a in itertools.product(rates,"BC")}|{(947,rates[1],a,True) for a in "BC"}
    cols=[]
    for trial in plan["trials"]:
        directory=args.raw/trial["key"];r=json.loads((directory/"run.json").read_bytes())
        if r["status"]!="complete":
            cols.append(dict(key=trial["key"],status=r["status"],error=r.get("error")))
            continue
        proof=json.loads((args.proofs/(trial["key"]+".json")).read_bytes())
        result=summarize(directory,args.inputs/trial["input"],proof,trial)
        cols.append(dict(key=trial["key"],status="complete",**result))
    with args.out.open("x") as out:
        json.dump(dict(rows=cols),out,indent=2);out.write("\n")
