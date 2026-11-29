"""Compare allocation diagnostic mechanisms on the same nine held-out input traces."""
import argparse
import gzip
import itertools
import json
from pathlib import Path
from statistics import median

METHODS = ("seq", "static", "occ", "dag", "static-coarse", "static-move", "occ-sparse",
           "dag-sparse", "dag-inline", "adaptive")
SEEDS = (71, 73, 79)
SCENARIOS = ("uniform", "shared", "hot")
FIELDS = ("trace_sha256", "initial_state_sha256", "state_sha256", "receipts_sha256", "counts")


def read(path):
    if json.loads((path/"manifest.json").read_bytes())["status"] != "complete":
        raise ValueError("incomplete allocation evidence")
    file = path/"observations.jsonl"
    if file.is_file():
        lines = file.read_text().splitlines()
    else:
        with gzip.open(file.with_suffix(".jsonl.gz"), "rt") as f:
            lines = f.readlines()
    table = {}
    for line in lines:
        row = json.loads(line)
        key = row["scenario"], row["seed"], row["method"], row["workers"]
        if row["status"] != "complete" or key in table:
            raise ValueError(("invalid cell", key))
        if row["allocation_profile"]["calls"] < 1 or row["allocation_profile"]["requested_bytes"] < 1:
            raise ValueError(("missing requested allocations", key))
        table[key] = row
    grid = {(s, i, m, 1 if m == "seq" else 4)
            for s, i, m in itertools.product(SCENARIOS, SEEDS, METHODS)}
    if table.keys() != grid:
        raise ValueError("incomplete allocation diagnostic")
    return table


def compare(a, b):
    results = []
    for scenario, method in itertools.product(SCENARIOS, METHODS):
        w = 1 if method == "seq" else 4
        datasets = {}
        for label, table in (("primary", a), ("repeat", b)):
            requested, calls = [], []
            for seed in SEEDS:
                key = scenario, seed, method, w
                row = table[key]
                reference = a[scenario, seed, "seq", 1]
                if any(row[field] != reference[field] for field in FIELDS):
                    raise ValueError(("allocation semantics differ", key))
                requested.append(row["allocation_profile"]["requested_bytes"])
                calls.append(row["allocation_profile"]["calls"])
            datasets[label] = dict(median_requested_bytes=median(requested),
                                   median_calls=median(calls), seed_requested_bytes=requested)
        results.append(dict(scenario=scenario, method=method, workers=w, **datasets))
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("primary", type=Path)
    p.add_argument("repeat", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    report = compare(read(args.primary), read(args.repeat))
    with args.out.open("x") as out:
        json.dump(report, out, indent=2)
        out.write("\n")
