"""Execute the finite open-loop RQ2 sweep after a frozen bounded replay pilot."""
import argparse
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import sys
import tempfile
from generate import SEEDS, write_trace
from pilot import BIN, ROOT, call, fields, git, run

METHODS = [("seq", 1), ("static", 4), ("occ", 4), ("dag", 4)]
ORDER_SEED = 20261130


def rates_from_pilot(rows, scenario):
    """One common geometric grid for all four methods within a scenario."""
    rates = []
    for method, workers in METHODS:
        matches = [r for r in rows if r["scenario"] == scenario and
                   r["method"] == method and r["workers"] == workers]
        if sorted(r["seed"] for r in matches) != sorted(SEEDS):
            raise ValueError(f"bounded pilot lacks a complete six-seed cell: {scenario}/{method}")
        rates.append(statistics.median(r["counts"]["commands"] * 1e9 / r["elapsed_ns"] for r in matches))
    lo = math.floor(math.log2(min(rates) / 2))
    hi = math.ceil(math.log2(max(rates) * 2))
    return [2**k for k in range(max(0, lo), hi+1)]


def summarize(window, count):
    events = window["events"]
    horizon = window["horizon_ns"]
    prefix = 0
    previous_done = 0
    previous_submit = 0
    for e in events:
        assert e["scheduled_ns"] == prefix * 10**9 // window["offered_commands_per_s"]
        assert e["scheduled_ns"] <= e["submitted_ns"] <= e["service_start_ns"] <= e["completed_ns"]
        assert e["submitted_ns"] >= previous_submit and e["service_start_ns"] >= previous_done
        prefix += e["commands"]
        previous_done = e["completed_ns"]
        previous_submit = e["submitted_ns"]
    assert prefix == count and horizon == count*10**9//window["offered_commands_per_s"]
    admitted = sum(e["commands"] for e in events if e["submitted_ns"] <= horizon)
    completed = sum(e["commands"] for e in events if e["completed_ns"] <= horizon)
    latency = sorted(e["completed_ns"]-e["scheduled_ns"] for e in events)
    p95 = latency[math.ceil(.95 * len(events))-1]
    quarter = horizon//4

    def mean_uncompleted(begin, end):
        # Integrate actual submitted-but-uncompleted command count, including service.
        area = sum(e["commands"] * max(0, min(e["completed_ns"], end)-max(e["submitted_ns"],begin))
                   for e in events)
        return area / (end-begin)

    early = mean_uncompleted(0,quarter)
    late = mean_uncompleted(horizon-quarter,horizon)
    tolerance = max(e["commands"] for e in events)
    return {
        "events": len(events), "admitted_by_horizon": admitted, "completed_by_horizon": completed,
        "unfinished_at_horizon": count-completed,"drained_after_horizon_ns": max(0, previous_done-horizon),
        "max_submit_lateness_ns": max(e["submitted_ns"]-e["scheduled_ns"] for e in events),
        "p95_scheduled_to_completion_ns": p95, "mean_uncompleted_first_quarter": early,
        "mean_uncompleted_last_quarter": late, "backlog_tolerance_commands": tolerance,
        "passes_finite_window": completed >= .99*count and p95 <= 20_000_000 and late <= early+tolerance,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bounded_observations",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--seed",type=int,choices=SEEDS,action="append")
    p.add_argument("--scenario",choices=["uniform","shared"],action="append")
    args = p.parse_args()
    obs = args.bounded_observations.read_bytes()
    rows = [json.loads(line) for line in obs.splitlines()]
    if any(r.get("status") != "complete" for r in rows):
        raise ValueError("failed bounded row")
    scenarios = args.scenario or ["uniform", "shared"]
    rates = {s: rates_from_pilot(rows,s) for s in scenarios}
    calibrated = {(r["scenario"],r["seed"]): fields(r) for r in rows if r["method"] == "seq"}
    for row in rows:
        if fields(row) != calibrated[(row["scenario"], row["seed"])]:
            raise ValueError("inconsistent reference in bounded pilot")
    if git("status","--porcelain"):
        raise SystemExit("commit the implementation before measurement")
    subprocess.run([str(Path.home()/".cargo/bin/cargo"),"build","--release","--locked","-j1",
                    "--manifest-path","experiments/scheduling/Cargo.toml"], cwd=ROOT,check=True)
    affinity = sorted(os.sched_getaffinity(0))
    os.sched_setaffinity(0,affinity[:4])
    dest = args.output.resolve()
    dest.mkdir(parents=True,exist_ok=False)
    cases = [(s,seed,m,w,r) for s in scenarios for seed in (args.seed or SEEDS)
             for m,w in METHODS for r in rates[s]]
    random.Random(ORDER_SEED).shuffle(cases)
    manifest = {
        "status":"running","source_sha":git("rev-parse","HEAD"),"dirty":False,
        "bounded_sha256":hashlib.sha256(obs).hexdigest(),"offered_commands_per_s":rates,
        "bounded_source_shas": sorted({r["source_sha"] for r in rows}),
        "binary_sha256":hashlib.sha256(BIN.read_bytes()).hexdigest(),"kernel":platform.release(),
        "os":platform.freedesktop_os_release().get("PRETTY_NAME"),"python":platform.python_version(),
        "cpu_model":next(x.split(":",1)[1].strip() for x in Path("/proc/cpuinfo").read_text().splitlines()
                         if x.startswith("model name")),"clock":"std::time::Instant",
        "rust":call(str(Path.home()/".cargo/bin/rustc"),"-Vv"),"inherited_affinity":affinity,
        "affinity":sorted(os.sched_getaffinity(0)),"cpu_quota":Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
        "memory_quota":Path("/sys/fs/cgroup/memory.max").read_text().strip(),"arguments":sys.argv[1:],
        "order_seed":ORDER_SEED,"planned_rows":len(cases),"start_utc":dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    def save():
        (dest/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
    save()
    try:
        with tempfile.TemporaryDirectory() as tmp, (dest/"observations.jsonl").open("x") as stream:
            refs = {}
            for ix,(scenario,seed,method,workers,rate) in enumerate(cases):
                active = dict(run_order=ix,scenario=scenario,seed=seed,method=method,workers=workers,offered_commands_per_s=rate)
                manifest["active_case"] = active
                failing_raw = None
                path = Path(tmp)/f"{scenario}-{seed}.json"
                if not path.exists():
                    write_trace(path,scenario,seed)
                    refs[path] = fields(run(BIN,"replay",path,"seq",1))
                    archived = calibrated[(scenario, seed)]
                    if refs[path] != archived:
                        raise ValueError("regenerated input or oracle differs from bounded calibration")
                invocation = [str(BIN),"load",str(path),method,str(workers),str(rate)]
                proc = subprocess.run(invocation,cwd=ROOT,capture_output=True,text=True)
                failing_raw = proc.stdout
                if proc.returncode:
                    (dest/"failed-stderr.txt").write_text(proc.stderr)
                    raise RuntimeError(f"load process exited {proc.returncode}")
                raw = json.loads(failing_raw)
                if fields(raw) != refs[path]:
                    raise ValueError(f"semantic mismatch at {scenario}, {seed}, {method}, {rate}")
                raw.update(scenario=scenario,offered_commands_per_s=rate,source_sha=manifest["source_sha"],
                           summary=summarize(raw["window"],raw["counts"]["commands"]),run_order=ix,status="complete")
                stream.write(json.dumps(raw,separators=(",",":"))+"\n")
                stream.flush()
                del manifest["active_case"]
                failing_raw = None
    except BaseException as error:
        if "failing_raw" in locals() and failing_raw is not None:
            (dest/"failed-stdout.txt").write_text(failing_raw)
        manifest.update(status="failed",error=repr(error))
        raise
    else:
        manifest["status"]="complete"
    finally:
        manifest["end_utc"]=dt.datetime.now(dt.timezone.utc).isoformat()
        save()


if __name__=="__main__":
    main()
