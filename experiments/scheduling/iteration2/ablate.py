"""Build, verify, or measure the preregistered second scheduler iteration."""
import argparse
import gzip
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
PACKAGE=ROOT/"experiments/scheduling"
sys.path.insert(0,str(PACKAGE))
from generate import SCENARIOS,SEEDS,write_trace
from pilot import BIN,fields,git,cgroup_limit
ARMS=["static","occ","dag","static-coarse","static-move","occ-sparse","dag-sparse","dag-inline","adaptive"]
METHODS=[("seq",1)]+[(m,w) for m in ARMS for w in (1,2,4)]
ORDER_SEED=20261130


def build():
    subprocess.run([str(Path.home()/".cargo/bin/cargo"),"build","--release","--offline","--locked","-j1",
        "--manifest-path",str(PACKAGE/"Cargo.toml")],cwd=ROOT,check=True)


def invoke(binary, mode, path, method, workers):
    args=[str(binary),mode,str(path),method,str(workers)]
    cp=subprocess.run(args,capture_output=True,text=True)
    if cp.returncode:
        raise RuntimeError({"invocation":args,"status":cp.returncode,"stderr":cp.stderr,"stdout":cp.stdout})
    return json.loads(cp.stdout)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=["build","check","measure"])
    p.add_argument("output",type=Path,nargs="?")
    args=p.parse_args()
    if args.mode=="build":
        build()
        return
    if args.output is None:
        p.error("supply a fresh output directory")
    if git("status","--porcelain"):
        raise SystemExit("source must be frozen")
    args.output.mkdir(parents=True,exist_ok=False)
    os.sched_setaffinity(0,sorted(os.sched_getaffinity(0))[:4])
    original=ROOT/"results/scheduling/primary/observations.jsonl"
    prior={}
    for line in original.read_text().splitlines():
        r=json.loads(line)
        if r["method"]=="seq": prior[r["scenario"],r["seed"]]=fields(r)
    reps=2 if args.mode=="measure" else 1
    groups=[(s,seed,rep) for s in SCENARIOS for seed in SEEDS for rep in range(reps)]
    rng=random.Random(ORDER_SEED)
    rng.shuffle(groups)
    manifest={"status":"running","mode":args.mode,"source":git("rev-parse","HEAD"),"dirty":False,
              "original_data_sha256":hashlib.sha256(original.read_bytes()).hexdigest(),"order_seed":ORDER_SEED,
              "binary_sha256":hashlib.sha256(BIN.read_bytes()).hexdigest(),"cpu_max":cgroup_limit("cpu.max"),
              "memory_max":cgroup_limit("memory.max"),"affinity":sorted(os.sched_getaffinity(0)),"started_unix_s":time.time(),
              "cpu_model":next(l.split(":",1)[1].strip() for l in Path("/proc/cpuinfo").read_text().splitlines() if l.startswith("model name")),
              "os":platform.freedesktop_os_release().get("PRETTY_NAME"),"kernel":platform.release(),
              "rust":subprocess.check_output([str(Path.home()/".cargo/bin/rustc"),"-Vv"],text=True).strip(),
              "python":platform.python_version(),"arguments":sys.argv[1:],"planned_rows":len(groups)*len(METHODS)}
    try:
        with tempfile.TemporaryDirectory() as tmp,(args.output/"observations.jsonl").open("x") as out:
            for scenario,seed,rep in groups:
                path=Path(tmp)/f"{scenario}-{seed}.json"
                write_trace(path,scenario,seed)
                ref=invoke(BIN,"replay",path,"seq",1)
                if fields(ref)!=prior[scenario,seed]:
                    raise ValueError(f"input or model disagrees with archived original: {path.name}")
                methods=METHODS.copy()
                rng.shuffle(methods)
                for ix,(method,workers) in enumerate(methods):
                    manifest["active_case"]=[scenario,seed,method,workers,rep]
                    mode="measure" if args.mode=="measure" else "replay"
                    row=invoke(BIN,mode,path,method,workers)
                    if "diagnostic" in row["stats"] or "allocation_profile" in row:
                        raise ValueError("diagnostic binary passed to uninstrumented matrix")
                    ok=fields(row)==fields(ref)
                    if mode=="replay":
                        ok=ok and row["state"]==ref["state"] and row["receipts"]==ref["receipts"]
                        if ok:
                            for k in ("state","receipts","elapsed_ns","block_ns","stats"):
                                del row[k]
                    row.update(status="complete" if ok else "failed",scenario=scenario,repetition=rep,within_pair_order=ix)
                    out.write(json.dumps(row,separators=(",",":"))+"\n")
                    out.flush()
                    if not ok: raise ValueError(f"semantic mismatch at {manifest['active_case']}")
        del manifest["active_case"]
        manifest["status"]="complete"
    except BaseException as e:
        manifest.update(status="failed",error=repr(e))
        raise
    finally:
        manifest["finished_unix_s"]=time.time()
        (args.output/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")


if __name__=="__main__":
    main()
