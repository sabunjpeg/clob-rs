"""Execute the typed upstream ledger fixture and independent native state/receipt oracle."""
import argparse
import base64
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.dont_write_bytecode=True
sys.path.insert(0,str(ROOT/"experiments/consensus/monad-policy"))
from verify import run_case, wire
sys.path.insert(0,str(ROOT/"experiments/scheduling"))
from generate import make_trace


def require(test,reason):
    if not test:
        raise ValueError(reason)


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def file_hash(path):
    with open(path,"rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def pack(root):
    result={}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            result[str(path.relative_to(root))]={"target":Path(os.readlink(path)).name}
        elif path.is_file():
            result[str(path.relative_to(root))]={"bytes_base64":base64.b64encode(path.read_bytes()).decode()}
    return result


def run(args,label,trace,manifest,dir,out):
    if not manifest:
        manifest=wire({"version":1,"markets":trace["markets"],"funding":trace["funding"],"initial":trace["initial"],
                       "payload_sha256":[sha(wire(b)) for b in trace["batches"]]})
    temp=dir/label
    temp.mkdir()
    check=run_case(args,label,trace,temp,manifest)["observation"]
    # The prefix oracle rewrites its temporary trace, so regenerate the full admission trace.
    tracefile,mf=temp/"trace.json",temp/"manifest.json"
    tracefile.write_bytes(wire(trace))
    mf.write_bytes(manifest)
    ledger,cache=temp/"ledger",temp/"cache"
    report=json.loads(subprocess.check_output([args.worker,"driver",ledger,mf,cache,tracefile]))
    require(len(report["blocks"])==len(check["blocks"])==len(trace["batches"])+3,"incomplete chain")
    require(report["interrupted_before_publish_signal"]==9 and report["native_result_reads"]>=2*len(check["blocks"]),
            "missing interrupted-read or durable policy path")
    for row,expected in zip(report["blocks"],check["blocks"],strict=True):
        header=row["result"]
        require(row["height"]==expected["height"] and row["application_id"]==expected["block_id"] and
            row["body_sha256"]==expected["body_sha256"] and header["stateRoot"]==expected["state"] and
            header["receiptsRoot"]==expected["ordered_block_receipts"],"policy/ledger semantic mismatch")
    require(report["blocks"][-1]["total_commands"]==check["commands"],"command count mismatch")
    heads=pack(ledger)
    require(len([v for k,v in heads.items() if k.startswith("headers/") and "bytes_base64" in v])==
            len(check["blocks"])+1,"branch header persistence")
    for head in ("proposed","voted","finalized"):
        require(heads[f"headers/{head}_head"]["target"]==report["recovered"]["upstream_id"][2:],"ledger head")
    blob=gzip.compress(wire({"manifest":json.loads(manifest),"trace":trace,"files":heads,
                             "report":report}),mtime=0)
    archive=out/(label+".json.gz")
    archive.write_bytes(blob)
    return {"label":label,"trace_sha256":sha(wire(trace)),"manifest_sha256":sha(manifest),
            "archive_sha256":sha(blob),"checked_heights":len(check["blocks"]),"commands":check["commands"],
            "typed_file_heads":{k:heads["headers/"+k+"_head"]["target"] for k in ("proposed","voted","finalized")},
            "application_id":report["recovered"]["application_id"],"final_state":check["state"],
            "ordered_receipts":check["all_receipts"],"cold_replayed":report["cold_replayed"],"native_result_reads":report["native_result_reads"],
            "interrupted_before_publish_signal":report["interrupted_before_publish_signal"],
            "branch_ids":[report["sibling"]["upstream_id"],report["blocks"][0]["upstream_id"]],
            "recovered_records_sha256":sha(wire(pack(cache.with_suffix(".recovered"))))}


def main():
    p=argparse.ArgumentParser()
    for name in ("worker","policy","oracle","out","quic_inputs"):
        p.add_argument("--"+name.replace("_","-"),type=Path,required=True)
    args=p.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    template=ROOT/"experiments/evm/markets/shared-collateral.json"
    mpath=args.quic_inputs/"manifest.json"
    m=json.loads(mpath.read_bytes())
    c=json.loads((args.quic_inputs/"config.json").read_bytes())
    batches=[json.loads((args.quic_inputs/"bodies"/f"{i+1}.json").read_bytes()) for i in range(len(m["payload_sha256"]))]
    require(sha(mpath.read_bytes())==c["manifest_sha256"] and all(sha(wire(b))==h for b,h in
            zip(batches,m["payload_sha256"],strict=True)),"QUIC manifest and scheduled body bytes")
    quic=dict(version=2,seed=c["seed"],markets=m["markets"],funding=m["funding"],initial=m["initial"],batches=batches)
    cases=[("shared-collateral",json.loads(template.read_bytes()),None),
           ("quic-"+str(c["seed"]),quic,mpath.read_bytes()),
           *[(s+"-41",make_trace(s,41),None) for s in ("uniform","hot","shared")]]
    with tempfile.TemporaryDirectory() as name:
        rows=[run(args,label,trace,mf,Path(name),args.out) for label,trace,mf in cases]
    report={"source":subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
            "artifacts_sha256":{k:file_hash(getattr(args,k)) for k in ("worker","policy","oracle")},
            "upstream":"4d03eac861510cb0c09f80221e55b5ac430d09d0","execution_submodule":"833104bca023e02e7fa6fce0a47626c5b91c3372",
            "cases":rows}
    (args.out/"observations.json").write_text(json.dumps(report,indent=2)+"\n")


if __name__=="__main__":
    main()
