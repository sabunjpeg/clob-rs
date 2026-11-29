"""Cross-check the actual Monad policy output against exact B input and executed validator records."""
import argparse
from collections import defaultdict
import gzip
import json
from pathlib import Path
import sys
sys.dont_write_bytecode = True
from tempfile import TemporaryDirectory
from verify import digest, require, run_case, wire


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--policy", type=Path)
    p.add_argument("--oracle", type=Path)
    p.add_argument("--observed", type=Path, help="reuse C output previously computed for these exact source bytes")
    p.add_argument("--inputs", required=True, type=Path)
    p.add_argument("--events", type=Path, help="directory containing all four nodeN.jsonl.gz archives")
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()
    if bool(args.policy) != bool(args.oracle) or bool(args.policy) == bool(args.observed):
        p.error("specify both --policy and --oracle or one retained --observed comparison")
    manifest_bytes = (args.inputs/"manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    config = json.loads((args.inputs/"config.json").read_bytes())
    ref_bytes = (args.inputs/"oracle.json").read_bytes()
    require(digest(manifest_bytes).hex() == config["manifest_sha256"] and digest(ref_bytes).hex() == config["oracle_sha256"], "wrong B inputs")
    batches = []
    for i, expected in enumerate(manifest["payload_sha256"], 1):
        body = (args.inputs/"bodies"/f"{i}.json").read_bytes()
        batch = json.loads(body)
        require(digest(body).hex() == expected and wire(batch) == body, "body bytes")
        batches.append(batch)
    trace = dict(version=2, seed=config["seed"], markets=manifest["markets"], funding=manifest["funding"],
                 initial=manifest["initial"], batches=batches)
    if args.observed:
        previous = json.loads(args.observed.read_bytes())
        require(previous["B_config"] == config, "retained observation source")
        observation = previous["observation"]
    else:
        with TemporaryDirectory() as temp:
            observation = run_case(args, "B-qualification", trace, Path(temp), manifest_bytes)["observation"]
    require(observation["manifest_sha256"] == "0x"+config["manifest_sha256"], "observed manifest")
    require(len(observation["blocks"]) == len(batches)+3, "complete C block coverage")
    actual = {r["height"]: [r[key][2:] for key in ("block_id","state","ordered_block_receipts")] for r in observation["blocks"]}
    actual[0] = [observation[key][2:] for key in ("genesis_id","genesis_state","empty_receipts")]
    reference = {r["height"]:r for r in json.loads(ref_bytes)}
    for h, values in actual.items():
        require(values == [reference[h][k] for k in ("block_id","state_root","receipts_root")], "B oracle disagreement")
    out = {"B_config":config,"B_oracle_heights_compared":sorted(actual),"observation":observation}
    if args.events:
        seen = defaultdict(set)
        for i in range(4):
            with gzip.open(args.events/f"node{i}.jsonl.gz","rt") as source:
                for line in source:
                    r = json.loads(line)
                    kind,h = r["kind"],r.get("height")
                    if kind not in ("executed","verified") or h not in actual:
                        continue
                    require(actual[h] == [r[k] for k in ("block_id","state_root","receipts_root")], "B validator disagreement")
                    if kind == "verified":
                        require(r["anchor_height"] == h+3, "delayed B event height")
                        if h+3 in actual:
                            require(r["anchor_id"] == actual[h+3][0], "delayed B anchor ID")
                    seen[kind,h].add(i)
        coverage = {kind:[len(seen[kind,h]) for h in range(1,len(batches)+1)] for kind in ("executed","verified")}
        require(all(count >= 3 for counts in coverage.values() for count in counts), "three-validator verified common prefix required")
        out["B_validator_counts_by_command_height"] = coverage
        out["events_source"] = args.events.name
    with args.out.open("x") as f:
        json.dump(out,f,indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
