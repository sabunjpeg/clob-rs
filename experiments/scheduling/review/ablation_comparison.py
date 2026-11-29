"""Verify two independent ablation matrices and reconstruct paired seed effects."""
import argparse
import functools
import gzip
import hashlib
import itertools
import json
from pathlib import Path
import random
import statistics

SCENARIOS = {"uniform": 24, "hot": 24, "shared": 24, "small-block": 96, "large-block": 6}
SEEDS = (41, 43, 47, 53, 59, 61)
ARMS = ("static", "occ", "dag", "static-coarse", "static-move", "occ-sparse",
        "dag-sparse", "dag-inline", "adaptive")
METHODS = [("seq", 1)] + list(itertools.product(ARMS, (1, 2, 4)))
FIELDS = ("trace_sha256", "initial_state_sha256", "state_sha256", "receipts_sha256", "counts")
COUNTERS = ("fallback_commands", "sparse_projections", "projections", "retries", "graph_levels",
            "critical_path_max", "owned_partition_blocks", "worker_dispatches",
            "singleton_direct_commands", "adaptive_partition_attempts", "adaptive_direct_blocks")
PAIRS = [("static", "static-coarse"), ("static-coarse", "static-move"), ("occ", "occ-sparse"),
         ("dag", "dag-sparse"), ("dag-sparse", "dag-inline"), ("static-move", "adaptive"),
         ("seq", "static-move"), ("seq", "adaptive"), ("seq", "occ-sparse"), ("seq", "dag-inline")]
BOOTSTRAP_SEED = 20261130


def load_panel(path):
    manifest = json.loads((path / "manifest.json").read_text())
    if manifest["status"] != "complete" or manifest["mode"] != "measure" or manifest["dirty"]:
        raise ValueError("expected a completed clean measurement")
    observations = path / "observations.jsonl"
    if not observations.exists():
        observations = path / "observations.jsonl.gz"
    opener = gzip.open if observations.suffix == ".gz" else open
    with opener(observations, "rb") as handle:
        raw = handle.read()
    rows = {}
    for line in raw.splitlines():
        row = json.loads(line)
        case = (row["scenario"], row["seed"], row["method"], row["workers"], row["repetition"])
        if row["status"] != "complete" or case in rows:
            raise ValueError(("duplicate or incomplete cell", case))
        times = row["block_ns"]
        if (len(times) != SCENARIOS[row["scenario"]] or min(times) <= 0
                or sum(times) > row["elapsed_ns"] or row["counts"]["commands"] != 1536):
            raise ValueError(("invalid clocks or counts", case))
        rows[case] = row
    expected = {(s, seed, m, w, r) for s in SCENARIOS for seed in SEEDS
                for m, w in METHODS for r in (0, 1)}
    if rows.keys() != expected or manifest["planned_rows"] != len(expected):
        raise ValueError(("incorrect grid", len(expected - rows.keys()), len(rows.keys() - expected)))
    for scenario, seed, rep in itertools.product(SCENARIOS, SEEDS, (0, 1)):
        group = [rows[scenario, seed, m, w, rep] for m, w in METHODS]
        if sorted(row["within_pair_order"] for row in group) != list(range(len(group))):
            raise ValueError("invalid randomized method ordering")
    return manifest, rows, hashlib.sha256(raw).hexdigest()


@functools.cache
def bootstrap_indices():
    rng = random.Random(BOOTSTRAP_SEED)
    return [[rng.randrange(len(SEEDS)) for _ in SEEDS] for _ in range(10000)]


def empirical_percentile(weights, q):
    position = q * (len(weights) - 1)
    index = int(position)
    return weights[index] + (position - index) * (weights[min(index + 1, len(weights)-1)] - weights[index])


def summarize_pair(rows, scenario, reference, candidate, workers):
    speeds = []
    for seed in SEEDS:
        def med(arm):
            w = 1 if arm == "seq" else workers
            return statistics.median(rows[scenario, seed, arm, w, rep]["elapsed_ns"] for rep in (0, 1))
        speeds.append(med(reference) / med(candidate))
    b = sorted(statistics.median(speeds[i] for i in draw) for draw in bootstrap_indices())
    return dict(paired_seed_speedups=speeds, median=statistics.median(speeds),
                percentile95=[empirical_percentile(b, 0.025), empirical_percentile(b, 0.975)])


def compare(primary, repeat):
    man_a, a, sha_a = load_panel(primary)
    man_b, b, sha_b = load_panel(repeat)
    for name in ("source", "original_data_sha256", "order_seed", "cpu_max", "affinity", "memory_max"):
        if man_a[name] != man_b[name]:
            raise ValueError(("inconsistent source, input, order or resources", name))
    if man_a["order_seed"] != BOOTSTRAP_SEED:
        raise ValueError("unexpected order seed")
    for key in a:
        scenario, seed, method, workers, rep = key
        oracle = a[scenario, seed, "seq", 1, 0]
        if any(row[field] != oracle[field] for row in (a[key], b[key]) for field in FIELDS):
            raise ValueError(("semantic discrepancy", key))
        if a[key]["within_pair_order"] != b[key]["within_pair_order"]:
            raise ValueError(("changed randomization", key))
        for name in COUNTERS:
            if a[key]["stats"][name] != b[key]["stats"][name]:
                raise ValueError(("different execution path", key, name))
    effects = []
    for scenario, (reference, candidate), workers in itertools.product(SCENARIOS, PAIRS, (1, 2, 4)):
        effects.append(dict(scenario=scenario, reference=reference, candidate=candidate, workers=workers,
                            primary=summarize_pair(a, scenario, reference, candidate, workers),
                            repeat=summarize_pair(b, scenario, reference, candidate, workers)))
    return dict(source=man_a["source"], primary_rows=len(a), repeat_rows=len(b),
                primary_observations_sha256=sha_a, repeat_observations_sha256=sha_b,
                primary_binary_sha256=man_a["binary_sha256"], repeat_binary_sha256=man_b["binary_sha256"],
                semantic_fields=list(FIELDS), deterministic_counters=list(COUNTERS), paired_seeds=list(SEEDS),
                bootstrap_seed=BOOTSTRAP_SEED, bootstrap_resamples=10000, effects=effects)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("primary", type=Path)
    parser.add_argument("repeat", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = compare(args.primary, args.repeat)
    with args.output.open("x") as out:
        json.dump(report, out, indent=2)
        out.write("\n")
