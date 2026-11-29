"""Package complete or failed trials, preserving the public evidence permitted by the collector."""
import argparse
import gzip
import json
from pathlib import Path
import shutil
import tarfile


def archive(raw, dest):
    dest.mkdir(parents=True,exist_ok=False)
    expected={"arrivals.json","events.jsonl.gz","quorum.json","run.json","certificates/public_keys",
              *(f"certificates/node{i}.sqlite.gz" for i in range(4))}
    plan=json.loads((raw/"plan.json").read_bytes())
    for t in plan["trials"]:
        name=t["key"]
        trial=raw/name
        files={str(p.relative_to(trial)) for p in trial.rglob('*') if p.is_file()}
        status=json.loads((trial/"run.json").read_bytes())["status"]
        allowed=expected if status=="complete" else expected|{f"node{i}-tail.log" for i in range(4)}
        if status not in ("complete","failed") or not expected<=files<=allowed:
            raise ValueError(("unrecognized artifacts or status",name,status,files^expected))
        with (dest/(name+".tar.gz")).open("xb") as f,gzip.GzipFile(filename="",mode="wb",fileobj=f,mtime=0) as c:
            with tarfile.open(fileobj=c,mode="w|") as tar:
                for member in sorted(files):
                    source=trial/member
                    info=tarfile.TarInfo(f"{name}/{member}")
                    info.size=source.stat().st_size
                    info.mode=0o644
                    with source.open("rb") as inp:tar.addfile(info,inp)
    shutil.copyfile(raw/"plan.json",dest/"plan.json")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("raw",type=Path)
    p.add_argument("dest",type=Path)
    a=p.parse_args()
    archive(a.raw,a.dest)
