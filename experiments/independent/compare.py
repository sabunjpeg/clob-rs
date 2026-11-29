"""Check independent replications against original semantic outcomes and report timing variance."""
import argparse
import gzip
import json
from pathlib import Path
from statistics import median


def required(directory, name):
    return json.loads((directory / name).read_bytes())


def observations(panel, directory):
    manifest = required(directory, "manifest.json")
    if manifest["status"] != "complete":
        raise ValueError(f"incomplete run: {directory}")
    filename = "raw.jsonl" if panel == "rq1" else "observations.jsonl"
    data = {}
    path = directory / filename
    if path.exists():
        lines = path.read_bytes().splitlines()
    else:
        lines = gzip.decompress((directory / (filename + ".gz")).read_bytes()).splitlines()
    for line in lines:
        row = json.loads(line)
        if panel == "rq1":
            if row["phase"] != "measure":
                continue
            if row["exit_code"] != 0:
                raise ValueError("failed measured invocation")
            actual = row["observation"]
            method = actual["method"]
            key = (row["scenario"], actual["seed"], method, 1)
            semantic = [actual[k] for k in ("commands", "trace_sha256", "init_code_sha256",
                "initial_state_sha256", "final_state_sha256", "receipts_sha256",
                "accepted_placements", "rejected", "successful_cancels", "fills", "filled_lots", "gas_used")]
        else:
            actual = row
            if row["status"] != "complete":
                raise ValueError("failed scheduler observation")
            key = (row["scenario"], row["seed"], row["method"], row["workers"])
            semantic = [actual[k] for k in ("trace_sha256", "initial_state_sha256", "state_sha256",
                "receipts_sha256", "counts")]
        if key in data or actual["elapsed_ns"] <= 0:
            raise ValueError(f"invalid or duplicated observation: {key}")
        data[key] = (semantic, actual["elapsed_ns"])
    if panel == "rq1":
        matrix = manifest["matrix"]
        planned = {(profile, seed, method, 1)
                   for profile in matrix["profiles"] for seed in matrix["seeds"]
                   for method in ("native", "evm")}
    else:
        planned = {(scenario, seed, method, workers)
                   for seed, scenario in manifest["cases"] for method, workers in manifest["methods"]}
    if not planned or data.keys() != planned:
        raise ValueError(f"observations differ from the frozen matrix: {directory}")
    return data


def compare(panel, original, replicated):
    if original.keys() != replicated.keys():
        raise ValueError("replication and original have different pairs")
    for key in original:
        if original[key][0] != replicated[key][0]:
            raise ValueError(f"semantic difference for {key}")

    groups = {}
    for (scenario, seed, method, workers), (_, elapsed) in sorted(original.items()):
        if (panel == "rq1" and method == "evm") or (panel == "rq2" and method == "seq"):
            continue
        reference = "evm" if panel == "rq1" else "seq"
        group = (scenario, method, workers)
        if group not in groups:
            groups[group] = {"original": [], "reproduction": []}
        ref_key = (scenario, seed, reference, 1)
        run_key = (scenario, seed, method, workers)
        groups[group]["original"].append(original[ref_key][1] / elapsed)
        groups[group]["reproduction"].append(replicated[ref_key][1] / replicated[run_key][1])

    return [
        dict(scenario=scenario, method=method, workers=workers, seeds=len(samples["original"]),
             median_original=median(samples["original"]),
             median_replication=median(samples["reproduction"]),
             original_seed_range=[min(samples["original"]), max(samples["original"])],
             replication_seed_range=[min(samples["reproduction"]), max(samples["reproduction"])])
        for (scenario, method, workers), samples in groups.items()
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("panel", choices=["rq1", "rq2"])
    parser.add_argument("original", type=Path)
    parser.add_argument("replication", type=Path)
    args = parser.parse_args()
    original, replicated = (observations(args.panel, d) for d in (args.original, args.replication))
    groups = compare(args.panel, original, replicated)
    print(json.dumps({"panel": args.panel, "matched_observations": len(original), "effects": groups}, indent=2))


if __name__ == "__main__":
    main()
