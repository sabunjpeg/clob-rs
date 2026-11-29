"""Independently reconstruct the original and repeated frozen load panels."""
from bisect import bisect_right
import csv
import gzip
import hashlib
from itertools import accumulate
import json
from math import ceil
from pathlib import Path
from statistics import mean
import sys


def reconstruct(observation, criteria):
    batches, scheduled, admitted, started, finished, *queues = zip(*observation["samples"])
    prefix = list(accumulate(batches, initial=0))
    rate = observation["offered_commands_per_s"]

    def through(events, time):
        return prefix[bisect_right(events, time)]

    assert list(scheduled) == [count * 10**9 // rate for count in prefix[:-1]]
    assert all(a <= b <= c <= d for a, b, c, d in zip(scheduled, admitted, started, finished))
    assert all(a <= b for a, b in zip(finished, started[1:]))
    assert all(a <= b for a, b in zip(admitted, admitted[1:]))
    for events, expected in zip((admitted, started, finished), queues[:3]):
        assert [through(admitted, t) - through(started, t) for t in events] == list(expected)
    assert [through(scheduled, t) - through(finished, t) for t in finished] == list(queues[3])

    commands = prefix[-1]
    horizon = commands * 10**9 // rate
    assert horizon == observation["arrival_horizon_ns"]
    completed = through(finished, horizon)
    submitted = through(admitted, horizon)
    assert observation["completed_by_horizon"] == completed
    assert observation["admitted_by_horizon"] == submitted
    assert observation["completed_after_horizon"] == commands - completed
    assert observation["last_completed_ns"] == finished[-1]
    assert observation["drain_ns"] == max(0, finished[-1] - horizon)
    assert commands == observation["commands"] == sum(
        observation[key] for key in ("rejected", "successful_cancels", "accepted_placements")
    )

    delays = sorted(stop - offer for stop, offer in zip(finished, scheduled))
    p95_ns = delays[ceil(len(delays) * .95) - 1]
    backlog = [through(scheduled, t) - through(finished, t) for t in scheduled]
    quarter = len(backlog) // 4
    change = mean(backlog[-quarter:]) - mean(backlog[:quarter])
    passed = (
        completed / commands >= criteria["completion_by_horizon_min"]
        and submitted / commands >= criteria["actual_admission_by_horizon_min"]
        and p95_ns <= criteria["scheduled_p95_ns_max"]
        and change <= criteria["late_minus_early_mean_backlog_max_commands"]
    )
    return {
        "p95_ms": p95_ns / 1e6, "completed_fraction": completed / commands,
        "backlog_change": change, "drain_ms": observation["drain_ns"] / 1e6, "passed": passed,
    }


def read_run(directory):
    manifest = json.loads((directory / "manifest.json").read_bytes())
    plan = manifest["plan"]
    assert manifest["status"] == "complete" and not manifest["status_before"]
    assert len(manifest["runs"]) == len(plan["cells"])
    observations = {}
    for arm, cell in zip(manifest["runs"], plan["cells"]):
        assert all(arm[k] == value for k, value in cell.items())
        payload = gzip.decompress((directory / arm["raw"]).read_bytes())
        assert hashlib.sha256(payload).hexdigest() == arm["raw_sha256"]
        data = json.loads(payload)
        key = (arm["method"], arm["rate"], arm["seed"])
        assert key not in observations
        assert key == (data["method"], data["offered_commands_per_s"], data["seed"])
        observations[key] = (data, reconstruct(data, plan["criteria"]))
    return manifest, observations


def compare(original, reproduction, output):
    manifest, first = read_run(original)
    repeated_manifest, repeated = read_run(reproduction)
    assert first.keys() == repeated.keys()
    for key in ("source", "plan", "affinity", "compiled_artifact_sha256", "cpu_quota", "memory_limit"):
        assert manifest[key] == repeated_manifest[key], key
    identities = (
        "trace_sha256", "initial_state_sha256", "final_state_sha256", "receipts_sha256",
        "init_code_sha256", "gas_used", "commands", "rejected", "successful_cancels",
        "accepted_placements", "fills",
    )
    rows = []
    for (method, rate, seed), (before, first_metrics) in first.items():
        after, repeat_metrics = repeated[method, rate, seed]
        assert all(before[k] == after[k] for k in identities), (method, rate, seed)
        rows.append({
            "method": method, "rate": rate, "seed": seed,
            **{"first_" + k: v for k, v in first_metrics.items()},
            **{"repeat_" + k: v for k, v in repeat_metrics.items()},
        })
    writer = csv.DictWriter(output, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: verify_load_reproduction.py ORIGINAL_DIR REPRODUCTION_DIR")
    compare(Path(sys.argv[1]), Path(sys.argv[2]), sys.stdout)
