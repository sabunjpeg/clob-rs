"""Archive original public inputs to analysis without retaining validator signing keys."""
import argparse
import gzip
import io
import json
from pathlib import Path
import shutil
import tarfile


FILES = ["run.json","arrivals.json","quorum.json","events.jsonl.gz","certificates/public_keys",
         *(f"certificates/node{i}.sqlite.gz" for i in range(4))]


def compress(path, raw):
    with path.open("xb") as f:
        with gzip.GzipFile(fileobj=f,mode="wb",mtime=0,filename="") as dst:
            dst.write(raw)


def archive_trial(source, name, destination):
    out=io.BytesIO()
    with tarfile.open(fileobj=out,mode="w") as tar:
        files = FILES + sorted(p.name for p in source.glob("node*-tail.log"))
        for item in files:
            data=(source/item).read_bytes()
            info=tarfile.TarInfo(f"{name}/{item}")
            info.mode=0o644
            info.size=len(data)
            tar.addfile(info, io.BytesIO(data))
    compress(destination, out.getvalue())


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("panel",type=Path)
    p.add_argument("audits",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--native",type=Path)
    args=p.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    (args.out/"audits").mkdir()
    plan=json.loads((args.panel/"plan.json").read_bytes())
    shutil.copy2(args.panel/"plan.json",args.out/"plan.json")
    for t in plan["trials"]:
        key=t["key"]
        source=args.panel/key
        archive_trial(source,key,args.out/(key+".tar.gz"))
        shutil.copy2(args.audits/(key+".json"),args.out/"audits"/(key+".json"))
    if args.native:
        n=args.out/"native"
        n.mkdir()
        shutil.copy2(args.native/"manifest.json",n/"manifest.json")
        compress(n/"observations.jsonl.gz",(args.native/"observations.jsonl").read_bytes())


if __name__=="__main__":
    main()
