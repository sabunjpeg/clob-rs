"""Run the missing-body, delayed-worker and real crash/rejoin qualification on live C."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from cluster_c import MonadNodes, ROOT, archive_public, common

sys.path.insert(0, str(ROOT/"experiments/iteration2/consensus"))
import qualify as original

if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("binary","library","inputs","out"):
        p.add_argument(name,type=Path)
    p.add_argument("--timeout",type=float,default=60)
    args=p.parse_args()
    args.mode="overlap"
    args.out.mkdir(parents=True,exist_ok=False)
    os.environ["LD_LIBRARY_PATH"]=str(args.library.resolve().parent)
    controller=SimpleNamespace(Nodes=MonadNodes,Observer=common.Observer,
                               body_release=common.body_release,archive_certificates=archive_public)
    report=dict(status="incomplete",mode=args.mode,panel="four-process C qualification",
                binary_sha256=original.sha256(args.binary.read_bytes()).hexdigest(),
                library_sha256=original.sha256(args.library.read_bytes()).hexdigest(),
                manifest_sha256=original.sha256((args.inputs/"manifest.json").read_bytes()).hexdigest(),
                delta_ms=150,worker_delay_us=75000,argv=sys.argv)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            original.qualify(args,Path(tmp),args.out,report,controller)
    except Exception as exc:
        report.update(status="failed",error=repr(exc))
        raise
    finally:
        (args.out/"qualification.json").write_text(json.dumps(report,indent=2)+"\n")
