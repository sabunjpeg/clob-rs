"""Calibrate, freeze and collect finite open-loop native/EVM replay panels."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import sys

BINARY = "target/evm-build/release/clob-evm"
ARTIFACT = "target/evm-tools/compiled.json"
COMMANDS = 131_072
SEEDS = [7, 41, 109]


def exact(*args):
    return subprocess.check_output(args, text=True).strip()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def dump(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def metadata():
    cpu = next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
               if line.startswith("model name"))
    return {
        "issue": 17, "source": exact("git", "rev-parse", "HEAD"),
        "status_before": exact("git", "status", "--porcelain"), "command": sys.argv,
        "binary_sha256": sha(Path(BINARY).read_bytes()),
        "compiled_artifact_sha256": sha(Path(ARTIFACT).read_bytes()),
        "cpu": cpu, "affinity": sorted(os.sched_getaffinity(0)), "platform": platform.platform(),
        "rustc": exact("rustc", "-Vv"), "cpu_quota": Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
        "memory_limit": Path("/sys/fs/cgroup/memory.max").read_text().strip(),
        "clock": "std::time::Instant, same process", "profile": "release",
        "gas_fork": "Cancun", "producer_threads": 1, "service_threads": 1,
    }


def collect(out, plan):
    out.mkdir(parents=True, exist_ok=False)
    manifest = {**metadata(), "plan": plan, "status": "incomplete", "runs": []}
    if manifest["status_before"]:
        raise ValueError("record clean source or commit local changes before collecting")
    cache = Path("target/evm-load-inputs")
    cache.mkdir(parents=True, exist_ok=True)
    paths = {}
    dump(out / "manifest.json", manifest)
    try:
        for seed in sorted({c["seed"] for c in plan["cells"]}):
            data = subprocess.check_output([BINARY, "load-trace", str(plan["commands"]), str(seed)])
            path = cache / f"{sha(data)}.json"
            path.write_bytes(data)
            paths[seed] = path
        fingerprint = {}
        for i, cell in enumerate(plan["cells"]):
            path = paths[cell["seed"]]
            args = [BINARY, "load", ARTIFACT, str(path), cell["method"], str(cell["rate"])]
            entry = {**cell, "command": args, "status": "running"}
            manifest["runs"].append(entry)
            dump(out / "manifest.json", manifest)
            result = subprocess.run(args, capture_output=True)
            if result.returncode:
                entry.update(status="failed", exit_code=result.returncode,
                             stderr=result.stderr.decode(errors="replace"))
                raise RuntimeError(f"cell {i} failed")
            obs = json.loads(result.stdout)
            if obs["trace_sha256"] != path.stem or obs["commands"] != plan["commands"]:
                raise ValueError(f"trace identity mismatch at cell {i}")
            if obs["seed"] != cell["seed"] or obs["offered_commands_per_s"] != cell["rate"] or obs["method"] != cell["method"]:
                raise ValueError(f"cell metadata mismatch at {i}")
            key = (obs["receipts_sha256"], obs["final_state_sha256"], obs["initial_state_sha256"], obs["fills"])
            if fingerprint.setdefault(cell["seed"], key) != key or obs["status"] != "complete":
                raise ValueError(f"cross-method or cross-rate disagreement at cell {i}")
            name = f"{i:02d}-{cell['method']}-{cell['seed']}-{cell['rate']}.json.gz"
            (out / name).write_bytes(gzip.compress(result.stdout, mtime=0))
            entry.update(status="complete", raw=name, raw_sha256=sha(result.stdout))
            dump(out / "manifest.json", manifest)
        manifest["status"] = "complete"
    except Exception as exc:
        manifest.update(status="failed", error=str(exc))
        raise
    finally:
        dump(out / "manifest.json", manifest)


def calibrate(out):
    # Send a burst above either service capacity and observe achieved replay after admission.
    cells = [{"method": method, "rate": 100_000_000, "seed": 41} for method in ("evm", "native")]
    collect(out, {"phase": "calibration", "commands": COMMANDS, "cells": cells})


def freeze(pilot, output):
    manifest = json.loads((pilot / "manifest.json").read_text())
    if manifest["status"] != "complete" or manifest["plan"]["phase"] != "calibration":
        raise ValueError("incomplete calibration")
    rates = {}
    capacity = {}
    for run in manifest["runs"]:
        data = gzip.decompress((pilot / run["raw"]).read_bytes())
        if sha(data) != run["raw_sha256"]:
            raise ValueError("corrupt pilot")
        raw = json.loads(data)
        # Replay duration in the saturated pilot starts at service of the first batch.
        cap = raw["commands"] * 1e9 / (raw["last_completed_ns"] - raw["samples"][0][3])
        method = run["method"]
        capacity[method] = cap
        quantum = 100 if method == "evm" else 1000
        rates[method] = sorted({max(quantum, round(f * cap / quantum) * quantum) for f in (0.5, 0.85, 1.25)})
    # Absolute anchor permits direct inspection at the same offered load.
    rates["native"] = sorted(set(rates["native"]) | {rates["evm"][1]})
    cells = [{"seed": seed, "method": method, "rate": rate}
             for seed in SEEDS for method, levels in rates.items() for rate in levels]
    random.Random(20261129).shuffle(cells)
    plan = {
        "phase": "finite cloud load sweep", "commands": COMMANDS,
        "calibration_sha256": sha((pilot / "manifest.json").read_bytes()), "pilot_commands_per_s": capacity,
        "seeds": SEEDS, "rate_levels": rates, "order_seed": 20261129,
        "criteria": {"completion_by_horizon_min": 0.99, "scheduled_p95_ns_max": 20_000_000,
                     "late_minus_early_mean_backlog_max_commands": 64, "actual_admission_by_horizon_min": 0.99},
        "cells": cells,
    }
    if output.exists():
        raise FileExistsError(output)
    dump(output, plan)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="phase", required=True)
    sub.add_parser("calibrate").add_argument("out", type=Path)
    freeze_parser = sub.add_parser("freeze")
    freeze_parser.add_argument("pilot", type=Path)
    freeze_parser.add_argument("out", type=Path)
    collect_parser = sub.add_parser("collect")
    collect_parser.add_argument("matrix", type=Path)
    collect_parser.add_argument("out", type=Path)
    args = parser.parse_args()
    if args.phase == "calibrate":
        calibrate(args.out)
    elif args.phase == "freeze":
        freeze(args.pilot, args.out)
    else:
        collect(args.out, json.loads(args.matrix.read_text()))


if __name__ == "__main__":
    main()
