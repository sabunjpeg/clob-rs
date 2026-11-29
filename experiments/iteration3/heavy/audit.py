"""Check signed histories and native receipts for all trials, including observed failure prefixes."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import sys

from run import ROOT
sys.path.insert(0, str(ROOT / "experiments/consensus"))
from verify_trial import check_dispatch, check_events, checked, delivery_floors, expected_chain, verify, verify_qcs


def partial(trial, inputs, verifier, report):
    if report["status"] != "failed":
        raise ValueError("unknown incomplete status")
    manifest = (inputs / "manifest.json").read_bytes()
    manifest_hash = hashlib.sha256(manifest).hexdigest()
    checked(manifest_hash == report["input"]["manifest_sha256"], "failed workload hash differs")
    logs = [[] for _ in range(4)]
    with gzip.open(trial / "events.jsonl.gz", "rt") as f:
        for line in f:
            r = json.loads(line)
            logs[r["node"]].append(r["event"])
    arrivals = json.loads((trial / "arrivals.json").read_bytes())
    # Build only released bodies plus the bounded trailing certificate suffix.
    tip = min(report["input"]["heights"]+12, len(arrivals)+12)
    chain = expected_chain(inputs, tip, body_directory="bodies")
    targets = [max((e["height"] for e in log if e["kind"]=="verified"), default=0) for log in logs]
    # No nonempty result has been confirmed when a node has yet to verify h=1.
    # Its existing signed history can still stop below delayed anchor height 3.
    nodes, count, roster_hash = verify_qcs(trial, chain, [h if h else -3 for h in targets], verifier)
    checked(roster_hash == report["public_keys_sha256"], "failed-run roster differs")
    for i,(node,log) in enumerate(zip(nodes,logs)):
        node["application_events"] = check_events(log, chain, targets[i])
        node["execution_and_votes"] = check_dispatch(log, chain, report["mode"], delivery_floors(arrivals,i))
        for e in log:
            if e["kind"]=="ordered":
                checked(e["height"]<=node["commit_height"],"unwitnessed partial order")
            if e["kind"]=="verified":
                checked(e["height"]+3<=node["commit_height"],"unwitnessed partial verification")
    return dict(original_status="failed", error=report["error"], mode=report["mode"],
                measured_window_started="start_ns" in report, released_nonempty=len(arrivals),
                input_sha256=manifest_hash, public_roster_sha256=roster_hash,
                observed_verified_tip_by_node=targets,nodes=nodes,distinct_aggregate_signatures_verified=count)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("trials",type=Path)
    p.add_argument("inputs",type=Path)
    p.add_argument("verifier",type=Path)
    p.add_argument("out",type=Path)
    args=p.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    plan=json.loads((args.trials/"plan.json").read_bytes())
    for t in plan["trials"]:
        path=args.trials/t["key"]
        report=json.loads((path/"run.json").read_bytes())
        if report["status"]=="complete":
            result=verify(path,args.inputs/t["input"],args.verifier.resolve())
        else:
            result=partial(path,args.inputs/t["input"],args.verifier.resolve(),report)
        (args.out/(t["key"]+".json")).write_text(json.dumps(result,indent=2)+"\n")


if __name__=="__main__":
    main()
