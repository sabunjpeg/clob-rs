"""Compare actual Monad policy output with the independent QUIC protocol's retained bytes."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def main():
    p = argparse.ArgumentParser()
    for k in ("policy","oracle","inputs","quic","out"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=True)
    manifest_file = a.inputs/"manifest.json"
    manifest = read(manifest_file)
    config = read(a.inputs/"config.json")
    expected = read(a.inputs/"oracle.json")
    n = len(manifest["payload_sha256"])
    require(n==config["heights"] and config["manifest_sha256"]==sha(manifest_file) and
            config["oracle_sha256"]==sha(a.inputs/"oracle.json"),"reference fixture provenance")
    bodies = []
    for pos,checksum in enumerate(manifest["payload_sha256"],1):
        body=a.inputs/"bodies"/f"{pos}.json"
        require(sha(body)==checksum,"manifest body hash")
        bodies.append(read(body))
    trace = {"version":2,"seed":config["seed"],"markets":manifest["markets"],
             "funding":manifest["funding"],"initial":manifest["initial"],"batches":bodies}
    observation = a.out/"cross-protocol.jsonl"
    with tempfile.TemporaryDirectory() as name:
        trace_file=Path(name)/"quic-input.json"
        trace_file.write_text(json.dumps(trace,separators=(",",":")))
        subprocess.run([sys.executable,ROOT/"experiments/consensus/monad-policy/verify.py",
            "--trace",trace_file,"--manifest",manifest_file,"--policy",a.policy,
            "--oracle",a.oracle,"--out",observation],check=True)
    result = read(observation)["observation"]
    check_rows = [{"height":0,"block_id":result["genesis_id"],"state":result["genesis_state"],
                   "ordered_block_receipts":result["empty_receipts"]}]+result["blocks"]
    for row in check_rows:
        h=row["height"]
        require(expected[h]["height"]==h and
                all(row[policy_key]=="0x"+expected[h][quic_key] for policy_key,quic_key in
                    (("block_id","block_id"),("state","state_root"),("ordered_block_receipts","receipts_root"))),
                f"normalized application commitment differs at height {h}")
        if h:
            require(row["anchor"]==(h-3 if h>=3 else None),"incorrect delayed reference")
    require(len(check_rows)==n+4,"all payload/anchor heights required")
    # Public witnesses below are already retained by QUIC. Cross-match each reported
    # result to the actual Monad policy values and the normalized anchoring proposal.
    nodes={}
    for node in range(4):
        path = a.quic/f"node{node}.jsonl.gz"
        events = [json.loads(line) for line in gzip.decompress(path.read_bytes()).splitlines()]
        verified=[ev for ev in events if ev.get("kind")=="verified" and ev["height"]<=n]
        heights=[]
        for ev in verified:
            h = ev["height"]
            require(1<=h<=n and ev["anchor_height"]==h+3,"wrong QUIC delayed source")
            actual = check_rows[h]
            require(actual["block_id"]=="0x"+ev["block_id"] and actual["state"]=="0x"+ev["state_root"] and
                actual["ordered_block_receipts"]=="0x"+ev["receipts_root"] and
                check_rows[h+3]["block_id"]=="0x"+ev["anchor_id"],"QUIC witness differs")
            heights.append(h)
        unique=sorted(set(heights))
        require(unique and unique==list(range(1,max(unique)+1)), "non-contiguous observed prefix")
        nodes[str(node)]={"verified_heights":unique,"events_sha256":sha(path)}
    summary={"repo_revision":subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
         "policy_executable_sha256":sha(a.policy),"oracle_sha256":sha(a.oracle),"manifest_sha256":sha(manifest_file),
         "quic_oracle_sha256":sha(a.inputs/"oracle.json"),"seed":config["seed"],
         "payloads":n,"commands":result["commands"],"checked_heights_including_genesis":len(check_rows),
         "matched_quic_witnesses":nodes,"state":result["state"],"all_receipts":result["all_receipts"],
         "mismatch_controls":result["mismatch_controls"],"unavailable_controls":result["unavailable_controls"]}
    (a.out/"cross-protocol-summary.json").write_text(json.dumps(summary,indent=2)+"\n")


if __name__=="__main__":
    main()
