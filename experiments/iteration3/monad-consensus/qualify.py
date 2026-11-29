"""Apply the common released-input and recovery exercise to four actual Monad processes."""
import argparse
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]


def load(name, path):
    spec=importlib.util.spec_from_file_location(name,path)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ("binary","library","inputs","output"):
        ap.add_argument(name,type=Path)
    ap.add_argument("--controller",type=Path,default=ROOT/"experiments/iteration3/comparison/cluster_c.py")
    ap.add_argument("--timeout",type=float,default=60)
    ap.add_argument("--keep-directory",type=Path,help="diagnostic private working directory (never share its node identity files)")
    args=ap.parse_args()
    args.mode="overlap"
    args.output.mkdir(parents=True,exist_ok=False)
    client=load("monad_cluster",args.controller)
    fixture=load("qualification",ROOT/"experiments/iteration2/consensus/qualify.py")
    adapter=SimpleNamespace(Nodes=client.MonadNodes,Observer=client.common.Observer,
                            body_release=client.common.body_release,archive_certificates=client.archive_public)
    os.environ["LD_LIBRARY_PATH"]=str(args.library.resolve().parent)
    report={"status":"incomplete","mode":args.mode,"argv":sys.argv,"delay_us":75000,"monad_delta_ms":150,
            "binary_sha256":sha256(args.binary.read_bytes()).hexdigest(),
            "library_sha256":sha256(args.library.read_bytes()).hexdigest(),
            "controller_sha256":sha256(args.controller.read_bytes()).hexdigest(),
            "manifest_sha256":sha256((args.inputs/"manifest.json").read_bytes()).hexdigest()}
    try:
        if args.keep_directory:
            args.keep_directory.mkdir(parents=True,exist_ok=False)
            fixture.qualify(args,args.keep_directory.resolve(),args.output,report,adapter)
        else:
            with tempfile.TemporaryDirectory() as tmp:
                fixture.qualify(args,Path(tmp),args.output,report,adapter)
    except Exception as err:
        report.update(status="failed",error=repr(err))
        raise
    finally:
        (args.output/"qualification.json").write_text(json.dumps(report,indent=2)+"\n")


if __name__=="__main__":
    main()
