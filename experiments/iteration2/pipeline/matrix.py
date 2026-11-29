"""Calibrate, prepare and run one frozen panel of paired A/B observations."""
import argparse
import gzip
import json
import math
from pathlib import Path
import random
import subprocess
import sys
from workload import prepare

HERE = Path(__file__).resolve().parent
BATCH = 32
PRELUDE = 8


def calibration(trial):
    r = json.loads((trial/"run.json").read_bytes())
    if r["status"] != "complete":
        raise ValueError("Cannot select load from incomplete calibration")
    seen = {16:{},40:{}}
    with gzip.open(trial/"events.jsonl.gz","rt") as f:
        for line in f:
            item = json.loads(line)
            event = item["event"]
            h = event["height"]
            if event["kind"]=="verified" and h in seen:
                seen[h].setdefault(item["node"],event["mono_ns"])
    third = [sorted(seen[h].values())[2] for h in (16,40)]
    return 24e9/(third[1]-third[0])


def plan(panel, rates):
    if panel=="calibration":
        return [dict(mode=m,seed=701,rate=64,heights=48,restart=False) for m in ("gated","overlap")]
    rng = random.Random(733 if panel=="primary" else 743)
    seeds = (709,719,727) if panel=="primary" else (739,)
    pairs = [(s,rate,False) for s in seeds for rate in rates]
    pairs.append((751 if panel=="primary" else 757,rates[1],True))
    rng.shuffle(pairs)
    trials = []
    for seed,rate,restart in pairs:
        modes = ["gated","overlap"]
        rng.shuffle(modes)
        for mode in modes:
            trials.append(dict(mode=mode,seed=seed,rate=rate, restart=restart,
               heights=PRELUDE+max(16,min(1000,math.ceil(30*rate)))))
    return trials


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("panel",choices=("calibration","primary","repeat"))
    ap.add_argument("out",type=Path)
    ap.add_argument("--inputs",type=Path,required=True)
    ap.add_argument("--calibration",type=Path)
    ap.add_argument("--binary",type=Path,required=True)
    ap.add_argument("--library",type=Path,required=True)
    ap.add_argument("--protocol-revision",required=True)
    ap.add_argument("--native-revision",required=True)
    ap.add_argument("--prepare-only",action="store_true")
    ap.add_argument("--timeout",type=float,default=45)
    args=ap.parse_args()
    rates,estimates=[],{}
    if args.panel!="calibration":
        for m in ("gated","overlap"):
            estimates[m]=calibration(args.calibration/f"701-64-{m}")
        rates=[max(.05,round(min(estimates.values())*f,2)) for f in (.6,1,1.5)]
        if len(set(rates))!=3:
            raise ValueError("Calibration returned indistinguishable loads")
    trials=plan(args.panel,rates)
    args.out.mkdir(parents=True,exist_ok=True)
    args.inputs.mkdir(parents=True,exist_ok=True)
    for trial in trials:
        seed,rate,n=trial["seed"],trial["rate"],trial["heights"]
        trial["input"]=f"{seed}-{n}-{BATCH}"
        trial["key"]=f"{seed}-{rate}-{trial['mode']}"
        inp=args.inputs/trial["input"]
        if not inp.exists():
            prepare(inp,seed,n,BATCH)
        cfg=json.loads((inp/"config.json").read_bytes())
        if (cfg["seed"],cfg["heights"],cfg["batch_size"])!=(seed,n,BATCH):
            raise ValueError("Mismatched prepared input")
    frozen=dict(panel=args.panel,estimates_blocks_s=estimates,rates=rates,trials=trials)
    plan_path=args.out/"plan.json"
    if plan_path.exists() and json.loads(plan_path.read_bytes())!=frozen:
        raise ValueError("Attempted change to recorded experimental plan")
    plan_path.write_text(json.dumps(frozen,indent=2)+"\n")
    if args.prepare_only:
        return
    failures=[]
    for trial in trials:
        out=args.out/trial["key"]
        if out.exists():
            raise FileExistsError(out)
        cmd=[sys.executable,"-B",str(HERE/"cluster.py"),str(args.binary),str(args.inputs/trial["input"]),
             str(out),trial["mode"],"--rate",str(trial["rate"]),"--prelude",str(PRELUDE),
             "--timeout",str(args.timeout),"--library",str(args.library),
             "--protocol-revision",args.protocol_revision,"--native-revision",args.native_revision]
        if trial["restart"]:
            cmd.append("--restart")
        print(trial["key"],flush=True)
        if subprocess.run(cmd).returncode!=0:
            failures.append(trial["key"])
            if args.panel=="calibration":
                break
    if failures:
        raise SystemExit("Failed trials: "+", ".join(failures))


if __name__=="__main__":
    main()
