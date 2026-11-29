"""Install a research executor as one package alongside an unchanged pinned Monad state machine."""
import argparse
from pathlib import Path
import shutil
import subprocess

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
MONAD="4d03eac861510cb0c09f80221e55b5ac430d09d0"
EXECUTION="833104bca023e02e7fa6fce0a47626c5b91c3372"


def head(path):
    return subprocess.check_output(["git","-C",path,"rev-parse","HEAD"],text=True).strip()


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("upstream",type=Path,help="fresh pinned Monad checkout, including its upstream execution submodule")
    ap.add_argument("--policy",type=Path,default=ROOT/"experiments/iteration3/monad-policy")
    ap.add_argument("--provider",type=Path,default=ROOT/"experiments/iteration3/monad")
    ap.add_argument("--transport",type=Path,default=ROOT/"experiments/iteration3/monad")
    ap.add_argument("--wal",type=Path,default=HERE)
    args=ap.parse_args()
    source=args.upstream.resolve()
    if head(source)!=MONAD or head(source/"monad-execution")!=EXECUTION:
        raise ValueError("Unexpected upstream and execution revisions")
    changes=subprocess.check_output(["git","-C",source,"diff","HEAD","--name-only"],text=True).splitlines()
    if any(p not in {"Cargo.lock","monad-execution"} for p in changes):
        raise ValueError(f"Unexpected tracked upstream source changes: {changes}")
    patch=HERE/"dependencies.patch"
    diff=subprocess.check_output(["git","-C",source,"diff","HEAD","--","Cargo.lock"])
    if not diff:
        subprocess.run(["git","-C",source,"apply",str(patch)],check=True)
    elif diff != patch.read_bytes():
        raise ValueError("upstream lock differs from the frozen harness-only addition")
    crate=source/"monad-clob-harness"
    (crate/"src").mkdir(parents=True,exist_ok=True)
    shutil.copyfile(HERE/"Cargo.toml",crate/"Cargo.toml")
    for directory,names in [(HERE,("main","identity","ledger","profile")),(args.wal,("wal",)),
                            (args.provider,("provider","reader")),(args.policy,("application","application_tests")),(args.transport,("network",))]:
        for name in names:
            shutil.copyfile(directory/(name+".rs"),crate/"src"/(name+".rs"))


if __name__=="__main__":
    main()
