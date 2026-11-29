"""Count post-change allocator requests across identical diagnostic traces."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import time


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=["build","run"])
    parser.add_argument("checkout",type=Path,help="clean measured scheduler checkout")
    parser.add_argument("output",type=Path,nargs="?")
    args=parser.parse_args()
    source=args.checkout.resolve()
    package=source/"experiments/scheduling"
    sys.path.insert(0,str(package))
    from generate import write_trace
    from pilot import fields,run,cgroup_limit
    binary=package/"target/release/clob-schedule-postalloc"
    if args.mode=="build":
        subprocess.run([str(Path.home()/".cargo/bin/cargo"),"build","--features","allocation-profile","--release",
            "--offline","--locked","-j1","--manifest-path",str(package/"Cargo.toml")],cwd=source,check=True)
        shutil.copy2(binary.with_name("clob-schedule"),binary)
        return
    if args.output is None:parser.error("run needs a fresh output directory")
    if subprocess.check_output(["git","status","--porcelain"],cwd=source):
        raise ValueError("measured checkout must be clean")
    args.output.mkdir(parents=True,exist_ok=False)
    os.sched_setaffinity(0,sorted(os.sched_getaffinity(0))[:4])
    methods=[("seq",1)]+[(m,4) for m in ["static","occ","dag","static-coarse","static-move","occ-sparse","dag-sparse","dag-inline","adaptive"]]
    cases=[(s,seed,m,w) for s in ["uniform","shared","hot"] for seed in [71,73,79] for m,w in methods]
    random.Random(20261130).shuffle(cases)
    report={"source":subprocess.check_output(["git","rev-parse","HEAD"],cwd=source,text=True).strip(),
            "dirty":False,"binary_sha256":hashlib.sha256(binary.read_bytes()).hexdigest(),"started_unix_s":time.time(),
            "clock": "allocator calls during the measured replay", "requested_bytes":"cumulative including reallocations",
            "affinity":sorted(os.sched_getaffinity(0)),"cpu_max":cgroup_limit("cpu.max"),"memory_max":cgroup_limit("memory.max"),
            "cases":len(cases),"args":sys.argv[1:]}
    try:
        with tempfile.TemporaryDirectory() as tmp,(args.output/"observations.jsonl").open("x") as out:
            refs={}
            for scenario,seed,method,workers in cases:
                path=Path(tmp)/f"{scenario}-{seed}.json"
                report["active"]=[scenario,seed,method,workers]
                if not path.exists():
                    write_trace(path,scenario,seed)
                    refs[path]=fields(run(binary,"replay",path,"seq",1))
                obs=run(binary,"measure",path,method,workers)
                ok=fields(obs)==refs[path] and obs["allocation_profile"]["calls"]>0
                obs.update(scenario=scenario,status="complete" if ok else "failed")
                out.write(json.dumps(obs,separators=(",",":"))+"\n")
                out.flush()
                if not ok:raise ValueError(f"semantic or instrumentation mismatch at {report['active']}")
        report["status"]="complete"
        del report["active"]
    except BaseException as e:
        report.update(status="failed",error=repr(e))
        raise
    finally:
        report["finished_unix_s"]=time.time()
        (args.output/"manifest.json").write_text(json.dumps(report,indent=2)+"\n")


if __name__=="__main__":
    main()
