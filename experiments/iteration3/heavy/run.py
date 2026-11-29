"""Prepare or collect the frozen four-validator execution sensitivity panels."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
PIPELINE = ROOT / "experiments/iteration2/pipeline"
sys.path.insert(0, str(PIPELINE))
from workload import prepare

HEIGHTS = 144
PRELUDE = 16
RATE = 49.5
SEEDS = [809, 811, 821]
CONDITIONS = [(32, 0), (256, 0), (1024, 0), (32, 12), (32, 30)]
ORDER = {"primary": 3559, "repeat": 3581, "holdout": 3607}
PROTOCOL = "98f3d051f91b5075a7014c20b77498763cb3bc94"
NATIVE = "983f98599c75b209c4eacd75135cb140bd648dc7"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_plan(panel):
    rng = random.Random(ORDER[panel])
    if panel == "holdout":
        pairs = [(827, 1024, 0), (827, 32, 30)]
    else:
        pairs = [(seed, size, delay) for seed in SEEDS for size, delay in CONDITIONS]
    rng.shuffle(pairs)
    trials = []
    for seed, size, delay in pairs:
        modes = ["gated", "overlap"]
        rng.shuffle(modes)
        for mode in modes:
            trials.append(dict(key=f"{seed}-{size}-{delay}-{mode}", seed=seed, batch_size=size,
                               sleep_ms=delay, mode=mode, input=f"{seed}-{HEIGHTS}-{size}"))
    return trials


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("panel", choices=ORDER)
    parser.add_argument("action", choices=["prepare", "run"])
    parser.add_argument("output", type=Path)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("--binary", type=Path, help="optimized QUIC validator")
    parser.add_argument("--library", type=Path, help="native evaluator shared library")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    trials = make_plan(args.panel)
    identities = {}
    for trial in trials:
        key = trial["input"]
        if key in identities:
            continue
        directory = args.inputs / key
        if args.action == "prepare" and not directory.exists():
            prepare(directory, trial["seed"], HEIGHTS, trial["batch_size"])
        config = json.loads((directory / "config.json").read_bytes())
        if (config["seed"], config["heights"], config["batch_size"]) != (
                trial["seed"], HEIGHTS, trial["batch_size"]):
            raise ValueError(f"incorrect workload for {key}")
        if config["manifest_sha256"] != sha(directory / "manifest.json") or config["oracle_sha256"] != sha(directory / "oracle.json"):
            raise ValueError(f"digest mismatch for {key}")
        identities[key] = config
    plan = dict(panel=args.panel, order_seed=ORDER[args.panel], rate=RATE, prelude=PRELUDE,
                measured_heights=HEIGHTS-PRELUDE, inputs=identities, trials=trials)
    plan_file = args.output / "plan.json"
    if plan_file.exists() and json.loads(plan_file.read_bytes()) != plan:
        raise ValueError("existing plan differs")
    if args.action == "prepare":
        plan_file.write_text(json.dumps(plan, indent=2) + "\n")
        return
    if not plan_file.is_file() or not args.binary or not args.library:
        parser.error("run needs a prepared plan, --binary and --library")
    if (len(os.sched_getaffinity(0)) != 4 or
            subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT)):
        parser.error("use a clean measured checkout and four-CPU process affinity")
    if any((args.output / t["key"]).exists() for t in trials):
        raise FileExistsError("existing trial in output directory")
    failed = []
    for trial in trials:
        name = trial["key"]
        print(name, flush=True)
        command = [sys.executable, "-B", str(PIPELINE / "cluster.py"), str(args.binary.resolve()),
                   str((args.inputs / trial["input"]).resolve()), str((args.output / name).resolve()),
                   trial["mode"], "--library", str(args.library.resolve()), "--protocol-revision", PROTOCOL,
                   "--native-revision", NATIVE, "--rate", str(RATE), "--prelude", str(PRELUDE),
                   "--timeout", "60", "--worker-delay-us", str(1000 * trial["sleep_ms"])]
        if subprocess.run(command, cwd=ROOT).returncode:
            failed.append(name)
    if failed:
        raise SystemExit(f"failed trials retained: {failed}")


if __name__ == "__main__":
    main()
