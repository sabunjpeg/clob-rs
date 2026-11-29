"""Check and time the selected original, sparse and adaptive arms on unseen inputs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"experiments/independent"))
from oracle import run as economic_model, digest
sys.path.insert(0,str(ROOT/"experiments/scheduling"))
from generate import write_trace
from pilot import fields

SEEDS=(1009,1013,1019)
SCENARIOS=("uniform","hot")
METHODS=[("seq",1)]+[(m,4) for m in ("occ","occ-sparse","dag","dag-sparse","dag-inline","adaptive")]
ORDER=39729


def hashfile(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument("action",choices=("check","measure"))
    args.add_argument("binary",type=Path)
    args.add_argument("out",type=Path)
    args.add_argument("--qualified",type=Path)
    a=args.parse_args()
    historical=json.loads((ROOT/"results/iteration2/scheduler/primary/ablation/manifest.json").read_bytes())
    binary=a.binary.resolve()
    if hashfile(binary)!=historical["binary_sha256"]:
        raise ValueError("different scheduler binary")
    if subprocess.check_output(["git","status","--porcelain"],cwd=ROOT) or len(os.sched_getaffinity(0))!=4:
        raise ValueError("requires a committed checkout and four CPU affinity")
    checked={}
    if a.action=="measure":
        if not a.qualified:args.error("measure requires --qualified with the completed exact-output run")
        manifest=json.loads((a.qualified/"manifest.json").read_bytes())
        if manifest["status"]!="complete" or manifest["binary_sha256"]!=hashfile(binary) or manifest["action"]!="check":
            raise ValueError("invalid qualified source")
        for line in (a.qualified/"observations.jsonl").read_bytes().splitlines():
            row=json.loads(line)
            key=row["scenario"],row["seed"],row["method"],row["workers"]
            if row["status"]!="complete" or key in checked:
                raise ValueError(("invalid qualification record",key))
            checked[key]=fields(row)
        if set(checked)!={(s,i,m,w) for s in SCENARIOS for i in SEEDS for m,w in METHODS}:
            raise ValueError("wrong qualification grid")
    groups=[(s,i,r) for s in SCENARIOS for i in SEEDS for r in range(2 if a.action=="measure" else 1)]
    order=random.Random(ORDER);order.shuffle(groups)
    a.out.mkdir(parents=True,exist_ok=False)
    meta=dict(source=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
              action=a.action,order=ORDER,binary_sha256=hashfile(binary),scheduler_source=historical["source"],
              affinity=sorted(os.sched_getaffinity(0)),cpu_max=Path('/sys/fs/cgroup/cpu.max').read_text().strip(),
              memory_max=Path('/sys/fs/cgroup/memory.max').read_text().strip(),cpu=next(line.split(":",1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name")),
              kernel=platform.release(),python=platform.python_version(),argv=sys.argv,started=time.time(),
              qualified_manifest_sha256=hashfile(a.qualified/"manifest.json") if a.qualified else None,
              expected_rows=len(groups)*len(METHODS),status="incomplete")
    try:
        with tempfile.TemporaryDirectory() as temp,(a.out/"observations.jsonl").open("x") as out:
            for s,i,r in groups:
                path=Path(temp)/f"{s}-{i}.json"
                write_trace(path,s,i)
                if a.action=="check":
                    t=json.loads(path.read_bytes())
                    genesis,state,receipts=economic_model(t["funding"],t["markets"],t["initial"],t["batches"],2)
                methods=METHODS.copy();order.shuffle(methods)
                for mi,(m,w) in enumerate(methods):
                    meta["active"]=[s,i,r,m,w]
                    cmd=[binary,"replay" if a.action=="check" else "measure",path,m,str(w)]
                    row=json.loads(subprocess.check_output(cmd))
                    if a.action=="check":
                        ok=(row.pop("state")==state and row.pop("receipts")==receipts and row["initial_state_sha256"]==genesis
                            and row["state_sha256"]==digest(state) and row["receipts_sha256"]==digest(receipts))
                        for k in ("elapsed_ns","block_ns","stats"):row.pop(k)
                    else:
                        ok=fields(row)==checked[s,i,m,w] and len(row["block_ns"])==24 and sum(row["block_ns"])<=row["elapsed_ns"]
                    ok=ok and row["method"]==m and row["seed"]==i and row["workers"]==w and row["trace_sha256"]==hashfile(path)
                    row.update(scenario=s,repetition=r,within_pair_order=mi,status="complete" if ok else "failed")
                    out.write(json.dumps(row,separators=(",",":"))+"\n");out.flush()
                    if not ok:raise ValueError(("mismatched observation",meta["active"]))
        meta.pop("active",None)
        meta["status"]="complete"
    except Exception as e:
        meta.update(status="failed",error=repr(e))
        raise
    finally:
        meta["finished"]=time.time()
        (a.out/"manifest.json").write_text(json.dumps(meta,indent=2)+"\n")
if __name__=="__main__":
    main()
