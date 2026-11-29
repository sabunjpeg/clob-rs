"""Run the established Reth comparison on the three prespecified unseen seeds."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT/"experiments/iteration2/bal"))
import run

SEEDS=(1009,1013,1019)
ORDER=39728

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("reth","core","compiled","native","out"):
        p.add_argument("--"+name,type=Path,required=True)
    args=p.parse_args()
    historical=json.loads((ROOT/"results/iteration2/bal/original/manifest.json").read_bytes())
    for key,sha in historical["binary_sha256"].items():
        if hashlib.sha256(getattr(args,key).read_bytes()).hexdigest()!=sha:
            raise ValueError("changed pinned artifact "+key)
    run.SEEDS=SEEDS
    sys.argv.extend(["--order",str(ORDER)])
    run.main()
