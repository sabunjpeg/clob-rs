"""Check two independent profiles and summarize costs without pooling worker wall time."""
import argparse
import gzip
import json
from pathlib import Path
from statistics import median

MODES = ("profile", "allocation-profile")
METHODS = [("seq", 1)] + [(m, w) for m in ("static", "occ", "dag") for w in (1, 4)]
SCENARIOS = ("uniform", "shared", "hot")
SEEDS = (71, 73, 79)
SEMANTICS = ("trace_sha256", "initial_state_sha256", "state_sha256", "receipts_sha256", "counts")


def load(directory):
    manifest = json.loads((directory / "manifest.json").read_bytes())
    if manifest["status"] != "complete" or manifest["dirty"]:
        raise ValueError(f"invalid source or incomplete pass in {directory}")
    f = directory / "observations.jsonl"
    raw = f.read_bytes() if f.exists() else gzip.decompress((directory/"observations.jsonl.gz").read_bytes())
    rows = {}
    for line in raw.splitlines():
        r = json.loads(line)
        key = r["scenario"], r["method"], r["workers"], r["seed"], r["diagnostic_build"]
        if key in rows or r["status"] != "complete":
            raise ValueError(f"duplicate or invalid observation {key}")
        rows[key] = r
    expected = {(s,m,w,i,b) for s in SCENARIOS for m,w in METHODS for i in SEEDS for b in MODES}
    if rows.keys() != expected:
        raise ValueError("incomplete diagnostic grid")
    for (s,m,w,i,b), row in rows.items():
        if any(row[field] != rows[s,"seq",1,i,b][field] for field in SEMANTICS):
            raise ValueError(f"non-equivalent diagnostic replay: {(s,m,w,i,b)}")
    return manifest, rows


def audit(original, repeat):
    ma, primary = load(original)
    mb, replicate = load(repeat)
    if ma["source"] != mb["source"] or ma["affinity"] != mb["affinity"]:
        raise ValueError("source or CPU budget mismatch")
    for key, row in primary.items():
        other = replicate[key]
        if any(row[field] != other[field] for field in SEMANTICS):
            raise ValueError(f"replication result differs: {key}")
        for counter in ["projections", "retries", "fallback_commands", "graph_levels", "critical_path_max"]:
            if row["stats"][counter] != other["stats"][counter]:
                raise ValueError(f"diagnostic path differs for {key}/{counter}")
        if key[-1] == "profile":
            for counter in ["dispatches","consumed_ids_cloned","live_orders_cloned","projected_accounts"]:
                if row["stats"]["diagnostic"][counter] != other["stats"]["diagnostic"][counter]:
                    raise ValueError(f"diagnostic copies differ for {key}/{counter}")
    def summarize(rows):
        groups=[]
        for scenario in SCENARIOS:
            for method, workers in METHODS:
                traces=[rows[scenario,method,workers,seed,"profile"] for seed in SEEDS]
                allocs=[rows[scenario,method,workers,seed,"allocation-profile"]["allocation_profile"] for seed in SEEDS]
                values = {}
                for name in ["clone_ns","ledger_preparation_ns","execution_and_reads_ns",
                             "delta_extraction_ns","dispatches","live_orders_cloned","consumed_ids_cloned",
                             "pool_wall_ns","publication_wall_ns","busiest_worker_ns"]:
                    values[name] = median(t["stats"]["diagnostic"][name] for t in traces)
                groups.append(dict(scenario=scenario,method=method,workers=workers,
                    median_instrumented_trace_ns=median(t["elapsed_ns"] for t in traces),
                    median_allocation_sample={k:median(row[k] for row in allocs) for k in allocs[0]},
                    median_profile_counters=values))
        return groups
    return dict(source=ma["source"],rows_verified_per_pass=len(primary),primary=summarize(primary),replication=summarize(replicate))


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("primary",type=Path)
    p.add_argument("repeat",type=Path)
    args=p.parse_args()
    print(json.dumps(audit(args.primary,args.repeat),indent=2))
