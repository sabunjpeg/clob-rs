"""Regenerate each fixture, replay all scheduler arms, and reconstruct the holdout ratios."""
import argparse
import csv
import hashlib
import itertools
import json
from pathlib import Path
import random
import statistics
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[3]
sys.dont_write_bytecode=True
sys.path.insert(0,str(ROOT/"experiments/independent"))
import oracle
sys.path.insert(0,str(ROOT/"experiments/scheduling"))
from generate import make_trace

SEEDS=(1009,1013,1019)
SCENARIOS=("uniform","hot")
ARMS=("seq","occ","occ-sparse","dag","dag-sparse","dag-inline","adaptive")
PAIRS=(("occ","occ-sparse"),("dag","dag-sparse"),("dag-sparse","dag-inline"),
       ("seq","adaptive"),("seq","occ-sparse"),("seq","dag-inline"))
SEMANTICS=("trace_sha256","initial_state_sha256","state_sha256","receipts_sha256","counts")


def require(test,reason):
    if not test:
        raise ValueError(reason)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def archival(folder):
    meta=json.loads((folder/"manifest.json").read_bytes())
    rows=[json.loads(l) for l in (folder/"observations.jsonl").read_bytes().splitlines()]
    reps=2 if meta["action"]=="measure" else 1
    groups=list(itertools.product(SCENARIOS,SEEDS,range(reps)))
    rand=random.Random(39729)
    rand.shuffle(groups)
    order=[]
    for scenario,seed,rep in groups:
        arms=list(ARMS)
        rand.shuffle(arms)
        order.extend((scenario,seed,rep,i,m,1 if m=="seq" else 4) for i,m in enumerate(arms))
    require(order==[tuple(r[k] for k in ("scenario","seed","repetition","within_pair_order","method","workers")) for r in rows],
            "missing, reordered, or duplicate cells")
    require(meta["status"]=="complete" and len(rows)==meta["expected_rows"] and meta["affinity"]==[0,1,2,3]
            and meta["cpu_max"]=="400000 100000" and meta["order"]==39729,"environment or grid")
    require(all(r["status"]=="complete" for r in rows),"failed row")
    return meta,{(r["scenario"],r["seed"],r["method"],r["repetition"]):r for r in rows}


def main():
    p=argparse.ArgumentParser()
    p.add_argument("binary",type=Path)
    p.add_argument("out",type=Path)
    args=p.parse_args()
    data=ROOT/"results/iteration3/holdout"
    checked,qual=archival(data/"scheduler-check")
    measured,timing=archival(data/"scheduler")
    historic=json.loads((ROOT/"results/iteration2/scheduler/primary/ablation/manifest.json").read_bytes())
    require(sha(args.binary)==historic["binary_sha256"]==checked["binary_sha256"]==measured["binary_sha256"],"wrong binary")
    require(sha(data/"scheduler-check/manifest.json")==measured["qualified_manifest_sha256"],"broken qualification link")
    require(checked["scheduler_source"]==measured["scheduler_source"]==historic["source"],"scheduler source differs")
    cases=[]
    with tempfile.TemporaryDirectory() as name:
        tracefile=Path(name)/"input.json"
        for scenario,seed in itertools.product(SCENARIOS,SEEDS):
            trace=make_trace(scenario,seed)
            tracefile.write_text(json.dumps(trace,separators=(",",":"))+"\n")
            genesis,state,receipts=oracle.run(trace["funding"],trace["markets"],trace["initial"],trace["batches"],2)
            identity=(sha(tracefile),genesis,oracle.digest(state),oracle.digest(receipts))
            require(len(receipts)==1536 and len(trace["batches"])==24 and all(len(b)==64 for b in trace["batches"]),"workload shape")
            for m in ARMS:
                ref=qual[scenario,seed,m,0]
                require(tuple(ref[k] for k in SEMANTICS[:4])==identity,"archived reference mismatch")
                row=json.loads(subprocess.check_output([args.binary,"replay",tracefile,m,str(1 if m=="seq" else 4)]))
                require(row["state"]==state and row["receipts"]==receipts,"complete independent replay mismatch")
                require(all(row[k]==ref[k] for k in SEMANTICS),"archived replay projection mismatch")
                for rep in range(2):
                    obs=timing[scenario,seed,m,rep]
                    require(all(obs[k]==ref[k] for k in SEMANTICS),"timing row differs from fresh replay")
                    require(len(obs["block_ns"])==24 and all(x>0 for x in obs["block_ns"]) and
                            sum(obs["block_ns"])<=obs["elapsed_ns"],"invalid timer boundary")
            cases.append({"scenario":scenario,"seed":seed,"independently_checked_commands":len(receipts),
                          "trace_sha256":identity[0],"state_sha256":identity[2],"receipts_sha256":identity[3]})
    table={}
    with (data/"analysis/scheduler.csv").open() as f:
        for row in csv.DictReader(f):
            key=(row.pop("scenario"),row.pop("reference"),row.pop("candidate"))
            require(key not in table,"duplicate reported contrast")
            table[key]={k:float(v) for k,v in row.items()}
    require(set(table)=={(s,a,b) for s in SCENARIOS for a,b in PAIRS},"missing contrast")
    for (scenario,base,arm),reported in table.items():
        ratios=[]
        for seed in SEEDS:
            def times(m):
                return statistics.median(timing[scenario,seed,m,r]["elapsed_ns"] for r in range(2))
            x=times(base)/times(arm)
            require(x==reported[f"seed_{seed}"],"incorrect paired ratio")
            ratios.append(x)
        require((min(ratios),statistics.median(ratios),max(ratios))==
                tuple(reported[k] for k in ("minimum","median","maximum")),"incorrect reduction")
    output={"held_out_seeds":SEEDS,"checked_release_binary_sha256":sha(args.binary),"cases":cases,"exact_cells":len(qual),
            "timed_cells_checked":len(timing),"paired_contrasts":len(table),"individual_seed_ratios":len(table)*len(SEEDS),
            "new_measurements":"correctness replay only","raw_timing_sha256":sha(data/"scheduler/observations.jsonl"),
            "reproduced_csv_sha256":sha(data/"analysis/scheduler.csv")}
    args.out.write_text(json.dumps(output,indent=2)+"\n")


if __name__=="__main__":
    main()
