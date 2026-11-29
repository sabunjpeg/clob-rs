"""Run an explicitly separate paired 150 ms pacemaker diagnostic on a censored condition."""
import argparse
import json
import os
from pathlib import Path
import random
import subprocess
import sys

from run import CONDITIONS, HEIGHTS, PIPELINE, PRELUDE, RATE, ROOT, NATIVE, PROTOCOL


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("out",type=Path)
    p.add_argument("inputs",type=Path)
    p.add_argument("--case",action="append",nargs=3,type=int,metavar=("SEED","SIZE","DELAY_MS"),required=True)
    p.add_argument("--binary",type=Path,required=True)
    p.add_argument("--library",type=Path,required=True)
    a=p.parse_args()
    if subprocess.check_output(["git","status","--porcelain"],cwd=ROOT) or len(os.sched_getaffinity(0))!=4:
        raise ValueError("a clean diagnosed source and four-CPU affinity are required")
    cases=sorted(set(tuple(case) for case in a.case))
    if any((size,ms) not in CONDITIONS for _,size,ms in cases):
        raise ValueError("unrecognized original condition")
    a.out.mkdir(parents=True,exist_ok=False)
    order=random.Random(3613)
    order.shuffle(cases)
    trials=[]; sources={}
    for seed,size,ms in cases:
        key=f"{seed}-{HEIGHTS}-{size}"
        config=json.loads((a.inputs/key/"config.json").read_bytes())
        if (config["seed"],config["heights"],config["batch_size"])!=(seed,HEIGHTS,size):
            raise ValueError("diagnostic input mismatch")
        sources[key]=config
        modes=["gated","overlap"]
        order.shuffle(modes)
        for mode in modes:
            trials.append(dict(key=f"{seed}-{size}-{ms}-{mode}",seed=seed,batch_size=size,
                               sleep_ms=ms,mode=mode,input=key))
    plan=dict(panel="pacemaker-diagnostic",pacemaker="150ms",order_seed=3613,rate=RATE,
              prelude=PRELUDE, measured_heights=HEIGHTS-PRELUDE,inputs=sources,trials=trials)
    (a.out/"plan.json").write_text(json.dumps(plan,indent=2)+"\n")
    failed=[]
    for t in trials:
        command=[sys.executable,"-B",str(PIPELINE/"cluster.py"),str(a.binary.resolve()),str((a.inputs/t["input"]).resolve()),
                 str((a.out/t["key"]).resolve()),t["mode"],"--library",str(a.library.resolve()),
                 "--native-revision",NATIVE,"--protocol-revision",PROTOCOL,"--rate",str(RATE),"--prelude",str(PRELUDE),
                 "--timeout","60","--worker-delay-us",str(1000*t["sleep_ms"]),"--network-delay","150ms"]
        if subprocess.run(command,cwd=ROOT).returncode:failed.append(t["key"])
    if failed:raise SystemExit(f"failed diagnostic trials retained: {failed}")


if __name__=="__main__":
    main()
