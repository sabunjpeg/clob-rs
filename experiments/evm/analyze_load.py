"""Recompute per-run open-loop metrics from timestamped batches and draw the rate curves."""
import argparse
from bisect import bisect_right
import csv
import gzip
import hashlib
from itertools import accumulate
import json
from math import ceil
from pathlib import Path
from statistics import mean, median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


def percentile(values, p):
    return sorted(values)[ceil(len(values) * p) - 1]


def summary(obs, criteria):
    n, scheduled, submitted, started, finished, *queues = zip(*obs["samples"])
    for times in [scheduled, submitted, started, finished]:
        assert list(times) == sorted(times)
    assert all(sc <= su <= st <= fi for sc, su, st, fi in zip(scheduled, submitted, started, finished))
    assert all(fin <= nxt for fin, nxt in zip(finished, started[1:]))
    prefix = list(accumulate(n, initial=0))
    assert prefix[-1] == obs["commands"]

    def count(times, ns):
        return prefix[bisect_right(times, ns)]

    def waiting(ns):
        return count(submitted, ns) - count(started, ns)

    for values, time in zip(queues[:3], [submitted, started, finished]):
        assert list(values) == [waiting(t) for t in time]
    assert list(queues[3]) == [count(scheduled, t) - count(finished, t) for t in finished]
    backlog = [count(scheduled, t) - count(finished, t) for t in scheduled]
    q = len(backlog) // 4
    early = mean(backlog[:q])
    late = mean(backlog[-q:])
    horizon = obs["arrival_horizon_ns"]
    assert horizon == prefix[-1] * 1_000_000_000 // obs["offered_commands_per_s"]
    assert obs["completed_by_horizon"] == count(finished, horizon)
    assert obs["admitted_by_horizon"] == count(submitted, horizon)
    assert obs["drain_ns"] == max(0, finished[-1] - horizon)
    fraction = obs["completed_by_horizon"] / prefix[-1]
    admitted = obs["admitted_by_horizon"] / prefix[-1]
    latency = [fi - sc for sc, fi in zip(scheduled, finished)]
    p95 = percentile(latency, .95)
    passed = (fraction >= criteria["completion_by_horizon_min"]
              and admitted >= criteria["actual_admission_by_horizon_min"]
              and p95 <= criteria["scheduled_p95_ns_max"]
              and late - early <= criteria["late_minus_early_mean_backlog_max_commands"])
    return {
        "method": obs["method"], "seed": obs["seed"], "offered_commands_per_s": obs["offered_commands_per_s"],
        "commands": prefix[-1], "batches": len(n), "completed_by_horizon_fraction": fraction,
        "admitted_by_horizon_fraction": admitted, "drain_ms": obs["drain_ns"] / 1e6,
        "p50_scheduled_ms": percentile(latency, .50) / 1e6,
        "p95_scheduled_ms": p95 / 1e6, "p99_scheduled_ms": percentile(latency, .99) / 1e6,
        "p95_producer_late_ms": percentile([su-sc for sc, su in zip(scheduled, submitted)], .95) / 1e6,
        "p95_service_ms": percentile([fi-st for st, fi in zip(started, finished)], .95) / 1e6,
        "max_waiting_commands": max(queues[0]), "early_mean_unfinished": early,
        "late_mean_unfinished": late, "late_minus_early_backlog": late - early,
        "criteria_met": passed,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    manifest = json.loads((args.run / "manifest.json").read_text())
    if manifest["status"] != "complete":
        raise ValueError("incomplete panel")
    rows = []
    for arm in manifest["runs"]:
        data = gzip.decompress((args.run / arm["raw"]).read_bytes())
        assert hashlib.sha256(data).hexdigest() == arm["raw_sha256"]
        rows.append(summary(json.loads(data), manifest["plan"]["criteria"]))
    args.output.mkdir(parents=True, exist_ok=True)
    with (args.output / "per-run.csv").open("w") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    fig, axes = plt.subplots(1, 2, figsize=(8.5, 3.5), constrained_layout=True, sharey=True)
    for ax, method, name, color in zip(axes, ["native", "evm"], ["Native Rust", "Solidity / REVM"], ["#285c82", "#a44f29"]):
        levels = sorted({r["offered_commands_per_s"] for r in rows if r["method"] == method})
        vals = [[r["p95_scheduled_ms"] for r in rows if r["method"] == method and r["offered_commands_per_s"] == level]
                for level in levels]
        centers = [median(v) for v in vals]
        ax.plot(levels, centers, "o-", lw=1.5, color=color)
        for x, v in zip(levels, vals):
            ax.vlines(x, min(v), max(v), lw=2, color=color)
            ax.scatter([x] * len(v), v, s=9, color=color, zorder=3)
        ax.axhline(20, color="#777", ls="--", lw=1)
        ax.set(xscale="log", yscale="log", title=name, xlabel="Offered commands/s")
        ax.grid(axis="y", alpha=.2)
    axes[0].set_ylabel("Scheduled-to-completion batch p95 (ms)")
    fig.savefig(args.output / "batch-latency.png", dpi=220)
    plt.close(fig)


if __name__ == "__main__":
    main()
