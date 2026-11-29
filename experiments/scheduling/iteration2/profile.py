"""Build both diagnostic binaries or run the frozen baseline diagnostic pass."""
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
ROOT=Path(__file__).resolve().parents[3]
PACKAGE=ROOT/"experiments/scheduling"
sys.path.insert(0,str(PACKAGE))
from generate import write_trace
from pilot import fields,git,run,cgroup_limit

MODES=["profile","allocation-profile"]
METHODS=[("seq",1)]+[(m,w) for m in ["static","occ","dag"] for w in (1,4)]
SEEDS=[71,73,79]
SCENARIOS=["uniform","shared","hot"]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=["build","run"])
    p.add_argument("output",type=Path)
    args=p.parse_args()
    base=PACKAGE/"target/release"
    binaries={mode:base/f"clob-schedule-{mode}" for mode in MODES}
    if args.mode=="build":
        for mode,dest in binaries.items():
            subprocess.run([str(Path.home()/".cargo/bin/cargo"),"build","--offline","--locked","--release","-j1",
                "--features",mode,"--manifest-path",str(PACKAGE/"Cargo.toml")],check=True,cwd=ROOT)
            shutil.copy2(base/"clob-schedule",dest)
        return
    if git("status","--porcelain"):
        raise SystemExit("freeze source first")
    args.output.mkdir(parents=True,exist_ok=False)
    os.sched_setaffinity(0,sorted(os.sched_getaffinity(0))[:4])
    rows=[(s,seed,m,w,mode) for s in SCENARIOS for seed in SEEDS for m,w in METHODS for mode in MODES]
    random.Random(20261130).shuffle(rows)
    manifest={"source":git("rev-parse","HEAD"),"dirty":False,"host":os.uname().release,
              "cpu_max":cgroup_limit("cpu.max"),"memory_max":cgroup_limit("memory.max"),
              "affinity":sorted(os.sched_getaffinity(0)),"started_unix_s":time.time(),"args":sys.argv,
              "rust":subprocess.check_output([str(Path.home()/".cargo/bin/rustc"),"-Vv"],text=True).strip(),
              "cpu_model":next(l.split(":",1)[1].strip() for l in Path("/proc/cpuinfo").read_text().splitlines() if l.startswith("model name")),
              "binaries":{k:hashlib.sha256(v.read_bytes()).hexdigest() for k,v in binaries.items()}}
    try:
        with tempfile.TemporaryDirectory() as temp,(args.output/"observations.jsonl").open("x") as out:
            refs={}
            for s,seed,m,w,mode in rows:
                manifest["active_case"]=[s,seed,m,w,mode]
                path=Path(temp)/f"{s}-{seed}.json"
                if not path.exists():
                    write_trace(path,s,seed)
                    refs[path]=fields(run(binaries["profile"],"replay",path,"seq",1))
                result=run(binaries[mode],"measure",path,m,w)
                ok=fields(result)==refs[path]
                result.update(scenario=s,diagnostic_build=mode,status="complete" if ok else "failed")
                out.write(json.dumps(result,separators=(",",":"))+"\n")
                out.flush()
                if not ok: raise ValueError("semantic mismatch")
        del manifest["active_case"]
        manifest["status"]="complete"
    except BaseException as e:
        manifest.update(status="failed",error=repr(e))
        raise
    finally:
        manifest["ended_unix_s"]=time.time()
        (args.output/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")

if __name__=="__main__":
    main()
