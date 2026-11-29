"""Calibrate or run matched B/C trials against the same release schedule."""
import argparse
import json
import math
import os
from pathlib import Path
import random
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PIPE = HERE.parents[1] / "iteration2/pipeline"
sys.path.insert(0, str(PIPE))
from matrix import calibration
from workload import prepare

B_SOURCE = "98f3d051f91b5075a7014c20b77498763cb3bc94"
NATIVE = "983f98599c75b209c4eacd75135cb140bd648dc7"
PRELUDE = 8
BATCH = 32


def plan(panel, calib):
    if panel == "calibration":
        estimates = {}
        pairs = [(907,64,False)]
    else:
        estimates = {arm: calibration(calib / f"907-64-{arm}") for arm in ("B","C")}
        rates = [round(min(estimates.values()) * k, 2) for k in (.6,1,1.5)]
        if min(rates) < .05 or len(set(rates)) != 3:
            raise ValueError("Calibration cannot distinguish three feasible offers")
        seeds = (911,919,929) if panel == "primary" else (937,)
        pairs = [(seed,r,False) for seed in seeds for r in rates]
        pairs.append((941 if panel == "primary" else 947,rates[1],True))
    order_seed = 967 if panel == "repeat" else 953
    rng = random.Random(order_seed)
    rng.shuffle(pairs)
    trials = []
    for seed, rate, restart in pairs:
        arms = ["B","C"]
        rng.shuffle(arms)
        n = 48 if panel == "calibration" else PRELUDE+max(16,min(384,math.ceil(12*rate)))
        for arm in arms:
            trials.append(dict(key=f"{seed}-{rate}-{arm}",arm=arm,seed=seed,rate=rate,
                               restart=restart,heights=n,input=f"{seed}-{n}-{BATCH}"))
    return dict(panel=panel,baseline="B",order_seed=order_seed,estimates_blocks_s=estimates,trials=trials)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("panel", choices=["calibration","primary","repeat"])
    ap.add_argument("out",type=Path)
    ap.add_argument("--inputs",type=Path,required=True)
    ap.add_argument("--calibration",type=Path)
    ap.add_argument("--hotstuff",type=Path,required=True)
    ap.add_argument("--monad",type=Path,required=True)
    ap.add_argument("--c-revision",required=True)
    ap.add_argument("--library",type=Path,required=True)
    ap.add_argument("--prepare-only",action="store_true")
    args = ap.parse_args()
    if args.panel != "calibration" and args.calibration is None:
        ap.error("calibration archives required for the paired load panel")
    recorded = plan(args.panel,args.calibration)
    args.out.mkdir(parents=True,exist_ok=True)
    args.inputs.mkdir(parents=True,exist_ok=True)
    for trial in recorded["trials"]:
        path = args.inputs / trial["input"]
        if not path.exists():
            if not args.prepare_only:
                ap.error("prepare inputs before timing")
            prepare(path,trial["seed"],trial["heights"],BATCH)
        config = json.loads((path/"config.json").read_bytes())
        if (config["seed"],config["heights"],config["batch_size"]) != (trial["seed"],trial["heights"],BATCH):
            raise ValueError("Wrong prepared fixture")
    plan_file = args.out/"plan.json"
    if plan_file.exists() and json.loads(plan_file.read_bytes())!=recorded:
        raise ValueError("Published plan and requested trial sequence differ")
    if args.prepare_only:
        plan_file.write_text(json.dumps(recorded,indent=2)+"\n")
        return
    if not plan_file.exists() or len(os.sched_getaffinity(0)) != 4:
        ap.error("Need a prepared study and four-CPU affinity")
    if any((args.out/t["key"]).exists() for t in recorded["trials"]):
        raise FileExistsError("One or more trials already exist")
    failed = []
    for t in recorded["trials"]:
        b = t["arm"] == "B"
        cmd = [sys.executable,"-B",str(PIPE/"cluster.py" if b else HERE/"cluster_c.py"),
               str((args.hotstuff if b else args.monad).resolve()),
               str((args.inputs/t["input"]).resolve()),str((args.out/t["key"]).resolve()),"overlap",
               "--rate",str(t["rate"]),"--timeout","60","--prelude",str(PRELUDE),
               "--library",str(args.library.resolve()),"--protocol-revision",B_SOURCE if b else args.c_revision,
               "--native-revision",NATIVE]
        if b:
            cmd.extend(["--study", "RQ3B"])
        if t["restart"]:
            cmd.append("--restart")
        print(t["key"],flush=True)
        if subprocess.run(cmd).returncode!=0:
            failed.append(t["key"])
            if args.panel=="calibration":
                break
    if failed:
        raise SystemExit(f"Retained incomplete trials: {failed}")


if __name__=="__main__":
    main()
