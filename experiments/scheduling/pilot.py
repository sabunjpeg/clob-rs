"""Run the frozen RQ2 component pilot or independently validate its regenerated input."""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import tempfile
import sys
from generate import SCENARIOS, SEEDS, write_trace

ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / "experiments/scheduling/target/release/clob-schedule"
METHODS = [("seq",1)] + [(m,w) for m in ["static","occ","dag"] for w in [1,2,4]]
ORDER_SEED = 20261129


def call(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


def git(*args):
    return call("git", *args)


def run(binary, mode, path, method, workers):
    return json.loads(call(str(binary), mode, str(path), method, str(workers)))


def fields(row):
    return tuple(row[k] for k in ["trace_sha256","initial_state_sha256","state_sha256","receipts_sha256","counts"])


def cgroup_limit(name):
    try:
        return (Path("/sys/fs/cgroup") / name).read_text().strip()
    except FileNotFoundError:
        return None


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["check","measure"])
    p.add_argument("output", type=Path, help="fresh directory outside the checkout")
    p.add_argument("--seed",type=int,choices=SEEDS,action="append")
    p.add_argument("--scenario",choices=SCENARIOS,action="append")
    args = p.parse_args()
    cases = [(seed,scenario) for seed in (args.seed or SEEDS) for scenario in (args.scenario or SCENARIOS)]
    order = random.Random(ORDER_SEED)
    order.shuffle(cases)
    dest = args.output.resolve()
    binary = BIN
    cargo = str(Path.home()/".cargo/bin/cargo")
    subprocess.run([cargo,"build","--locked","--release","-j1","--manifest-path","experiments/scheduling/Cargo.toml"],cwd=ROOT,check=True)
    dirty = git("status","--porcelain")
    if args.mode == "measure" and dirty:
        raise SystemExit("freeze changes and build the clean measured revision first")
    inherited_affinity = sorted(os.sched_getaffinity(0))
    os.sched_setaffinity(0, inherited_affinity[:4])
    dest.mkdir(parents=True,exist_ok=False)
    cpuinfo = Path("/proc/cpuinfo").read_text().splitlines()
    manifest = dict(mode=args.mode, status="running",source_sha=git("rev-parse","HEAD"), dirty=bool(dirty),
                    dirty_files=dirty, binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
                    python=platform.python_version(), rust=call(str(Path.home()/".cargo/bin/rustc"),"-Vv"),
                    kernel=platform.release(), os=platform.freedesktop_os_release().get("PRETTY_NAME"),
                    cpu_model=next(x.split(":",1)[1].strip() for x in cpuinfo if x.startswith("model name")),
                    inherited_affinity=inherited_affinity, affinity=sorted(os.sched_getaffinity(0)),cpu_max=cgroup_limit("cpu.max"),
                    memory_max=cgroup_limit("memory.max"),
                    start_utc=dt.datetime.now(dt.timezone.utc).isoformat(), arguments=sys.argv[1:],
                    methods=METHODS,order_seed=ORDER_SEED,cases=cases,clock="std::time::Instant (monotonic)")
    def save():
        (dest/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
    save()
    try:
        with tempfile.TemporaryDirectory() as td, (dest/"observations.jsonl").open("x") as stream:
            for seed,scenario in cases:
                path=Path(td)/f"{scenario}-{seed}.json"
                write_trace(path,scenario,seed)
                methods = METHODS.copy()
                order.shuffle(methods)
                # Do not use this independent oracle invocation as a measured observation.
                reference = run(binary,"replay",path,"seq",1)
                for ix,(method,workers) in enumerate(methods):
                    row=run(binary,"measure" if args.mode=="measure" else "replay",path,method,workers)
                    if fields(row) != fields(reference):
                        raise RuntimeError(f"oracle mismatch: {scenario} {seed} {method} {workers}")
                    if args.mode == "check":
                        assert row["state"] == reference["state"] and row["receipts"] == reference["receipts"]
                        for k in ("state","receipts","elapsed_ns","block_ns","stats"):
                            del row[k]
                    row.update(scenario=scenario, source_sha=manifest["source_sha"], run_order=ix, status="complete")
                    stream.write(json.dumps(row,separators=(",",":"))+"\n")
                    stream.flush()
        manifest["status"]="complete"
    except BaseException as e:
        manifest.update(status="failed",error=repr(e))
        raise
    finally:
        manifest["end_utc"]=dt.datetime.now(dt.timezone.utc).isoformat()
        save()


if __name__ == "__main__":
    main()
