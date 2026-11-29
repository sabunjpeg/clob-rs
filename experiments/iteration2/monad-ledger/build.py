"""Prepare a fresh pinned Monad checkout, then build the filestream fixture/worker executable."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
POLICY=HERE.parents[1]/"consensus/monad-policy"
DEPENDENCIES=["alloy-rlp","monad-block-persist","monad-bls","monad-executor","monad-executor-glue",
              "monad-ledger","monad-node-config","monad-secp","monad-validator"]


def main():
    p=argparse.ArgumentParser()
    p.add_argument("upstream",type=Path)
    args=p.parse_args()
    root=args.upstream.resolve()
    subprocess.run([sys.executable,POLICY/"prepare.py",root],check=True)
    package=root/"monad-eth-block-policy"
    toml=package/"Cargo.toml"
    toml.write_text(toml.read_text().replace("[dev-dependencies]\n","[dev-dependencies]\n"+
                    "".join(d+(".workspace = true\n" if d!="monad-node-config" else ' = { workspace = true, features = ["crypto"] }\n') for d in DEPENDENCIES)))
    lock=root/"Cargo.lock"
    before,part=lock.read_text().split('name = "monad-eth-block-policy"\n',1)
    block,after=part.split("\n[[package]]",1)
    pre,decl=block.split("dependencies = [\n",1)
    names,trailing=decl.split("]\n",1)
    entries=sorted(set(names.splitlines())|set([' "'+d+'",' for d in DEPENDENCIES]))
    lock.write_text(before+'name = "monad-eth-block-policy"\n'+pre+"dependencies = [\n"+
                    "\n".join(entries)+"\n]\n"+trailing+"\n[[package]]"+after)
    example=package/"examples/clob_file_worker.rs"
    example.parent.mkdir(exist_ok=True)
    example.write_bytes((POLICY/"native_clob.rs").read_bytes()+b"\n"+(HERE/"production.rs").read_bytes()+b"\n"+(HERE/"reader.rs").read_bytes()+b"\n"+(HERE/"worker.rs").read_bytes())
    env=dict(os.environ,CARGO_PROFILE_DEV_DEBUG="0",CARGO_PROFILE_TEST_DEBUG="0",CARGO_BUILD_JOBS="1")
    subprocess.run(["cargo","+1.97.1","build","--locked","-j1","-p","monad-eth-block-policy",
                    "--example","clob_file_worker"],cwd=root,env=env,check=True)


if __name__=="__main__":
    main()
