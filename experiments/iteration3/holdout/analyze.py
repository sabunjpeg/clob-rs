"""Reconstruct signed BAL inputs and paired holdout effects against the exact scheduler oracle."""
import argparse
import csv
import itertools
import json
from pathlib import Path
from statistics import median
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"experiments/iteration2/bal-independent"))
import verify
from scheduler import METHODS, SEEDS, SCENARIOS, fields, hashfile


def save(path, rows):
    with path.open("x",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def read_rows(path):
    return [json.loads(line) for line in (path/"observations.jsonl").read_bytes().splitlines()]


def run(bal, qualified, measured, out):
    verify.GRID=set(itertools.product(SEEDS,(32,128)))
    bm, identities, ratios=verify.verify_panel(bal,39728)
    history=json.loads((ROOT/"results/iteration2/bal/original/manifest.json").read_bytes())
    if bm["binary_sha256"]!=history["binary_sha256"] or bm["runtime_sha256"]!=history["runtime_sha256"]:
        raise ValueError("historical BAL artifact changed")
    configs={json.loads((p/"manifest.json").read_bytes())["action"]:json.loads((p/"manifest.json").read_bytes()) for p in (qualified,measured)}
    if (configs["check"]["status"]!="complete" or configs["measure"]["status"]!="complete"
            or configs["measure"]["qualified_manifest_sha256"]!=hashfile(qualified/"manifest.json")
            or configs["measure"]["binary_sha256"]!=configs["check"]["binary_sha256"]):
        raise ValueError("incorrect qualification manifests")
    checked={}; times={}
    for r in read_rows(qualified):
        key=r["scenario"],r["seed"],r["method"],r["workers"]
        if key in checked or r["status"]!="complete":raise ValueError(("bad exact record",key))
        checked[key]=fields(r)
    grid={(s,i,m,w) for s in SCENARIOS for i in SEEDS for m,w in METHODS}
    if set(checked)!=grid:raise ValueError("incomplete exact grid")
    for r in read_rows(measured):
        key=r["scenario"],r["seed"],r["method"],r["workers"]
        k=(*key,r["repetition"])
        if (k in times or r["status"]!="complete" or fields(r)!=checked[key]
                or len(r["block_ns"])!=24 or sum(r["block_ns"])>r["elapsed_ns"] or min(r["block_ns"])<=0):
            raise ValueError(("timed validation",k))
        times[k]=r["elapsed_ns"]
    if set(times)!={(*k,rep) for k in grid for rep in (0,1)}:raise ValueError("incomplete timing grid")
    out.mkdir(exist_ok=False,parents=True)
    rows=[]
    for size,cache,measure in sorted({(sz,c,m) for _,sz,c,m in ratios}):
        paired=[ratios[i,size,cache,measure] for i in SEEDS]
        rows.append(dict(size=size,cache=cache,measure=measure,seed_1009=paired[0],seed_1013=paired[1],
                         seed_1019=paired[2],median=median(paired),minimum=min(paired),maximum=max(paired)))
    save(out/"bal.csv",rows)
    rows=[]
    contrasts=[("occ","occ-sparse"),("dag","dag-sparse"),("dag-sparse","dag-inline"),
               ("seq","adaptive"),("seq","occ-sparse"),("seq","dag-inline")]
    for scenario,(base,arm) in itertools.product(SCENARIOS,contrasts):
        def elapsed(i,m):
            return median(times[scenario,i,m,1 if m=="seq" else 4,r] for r in (0,1))
        paired=[elapsed(i,base)/elapsed(i,arm) for i in SEEDS]
        rows.append(dict(scenario=scenario,reference=base,candidate=arm,seed_1009=paired[0],seed_1013=paired[1],
                         seed_1019=paired[2],median=median(paired),minimum=min(paired),maximum=max(paired)))
    save(out/"scheduler.csv",rows)
    print(f"{len(identities)} BAL inputs, {len(ratios)} seed ratios, {len(checked)} exact and {len(times)} timed scheduler rows verified.")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("bal","qualified","measured","out"):p.add_argument(name,type=Path)
    args=p.parse_args()
    run(args.bal,args.qualified,args.measured,args.out)
