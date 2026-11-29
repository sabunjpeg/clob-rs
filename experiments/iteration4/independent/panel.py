"""Replay the published economic and signed histories and reconstruct the finite-window outcomes."""
import argparse
import gzip
import importlib.util
import json
from pathlib import Path
import random
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location("economic_metrics", ROOT/"experiments/iteration3/bc-review/metrics.py")
economic = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(economic)
CONDITIONS = ("B-stock", "C-stock", "C100-d50", "C100-d100", "C200-d50", "C300-d50",
              "C300-d100", "C400-d50")
ALL_PANELS = ("primary", "repeat", "capacity", "profile")


def checked(value, message):
    if not value:
        raise ValueError(message)


def load(path):
    return json.loads(path.read_bytes())


def expected(panel):
    seeds, names, order = {
        "primary": ((911, 929), CONDITIONS, 1709),
        "repeat": ((1451,), CONDITIONS, 1721),
        "capacity": ((1499,), ("C100-d50", "C200-d50", "C300-d50", "C400-d50"), 1723),
        "profile": ((911,), ("C100-d50", "C300-d50"), 1733),
    }[panel]
    keys = [f"{seed}-{name}" for seed in seeds for name in names]
    random.Random(order).shuffle(keys)
    return keys, order


def fixture_and_release(panel, trial, run, inputs):
    key, name = trial["key"], trial["condition"]
    seed = int(key.split("-")[0])
    block_count, rate = (48, 24) if panel == "capacity" else (68, 4.92)
    if name in ("B-stock", "C-stock"):
        pace, delta = (None, 50) if name == "B-stock" else (300, 50)
    else:
        left, right = name.split("-")
        pace, delta = int(left[1:]), int(right[1:])
    fixture = f"{seed}-{block_count}-32"
    checked(key == f"{seed}-{name}" and trial["seed"] == seed and trial["arm"] == name[0]
            and trial["input"] == fixture and trial["restart"] is False and trial["heights"] == block_count
            and trial["rate"] == rate and trial["pace_ms"] == pace and trial["delta_ms"] == delta, "case identity")
    checked(run["issue"] == 95 and run["panel"] == panel and run["condition"] == name
            and run["implementation"] == name[0] and run["vote_pace_ms"] == pace and run["delta_ms"] == delta
            and run["profiled"] == (panel == "profile") and not run["driver_dirty"], "run identity")
    if run["status"] == "complete":
        checked(run["input"] == load(inputs/fixture/"config.json") and run["input"]["heights"] == block_count
                and run["input"]["seed"] == seed and run["input"]["batch_size"] == 32
                and run["affinity"] == [0, 1, 2, 3] and run["prelude"] == 8, "input or machine")
        if not name.endswith("-stock"):
            checked(run["configured_vote_pace_ms_by_replica"] == [pace] * 4, "pace readback failed")
    return inputs / fixture


def capacity_rate(directory):
    local = {}
    with gzip.open(directory/"events.jsonl.gz", "rt") as entries:
        for line in entries:
            rec = json.loads(line)
            e = rec["event"]
            if e["kind"] == "verified" and e["height"] in (12, 40):
                local.setdefault(e["height"], {}).setdefault(rec["node"], e["mono_ns"])
    times = [sorted(local[h].values())[2] for h in (12, 40)]
    checked(times[1] > times[0], "capacity interval")
    return 28e9 / (times[1] - times[0])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("b_checker", type=Path)
    p.add_argument("c_checker", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--inputs", type=Path, help="Defaults to ROOT/inputs")
    p.add_argument("--panel", choices=ALL_PANELS, action="append", help="Defaults to all four panels")
    args = p.parse_args()
    result = []
    seen_rosters, releases = set(), {}
    for panel in args.panel or ALL_PANELS:
        directory = args.root/panel
        plan = load(directory/"plan.json")
        keys, order = expected(panel)
        checked([t["key"] for t in plan["trials"]] == keys and plan["order_seed"] == order
                and plan["panel"] == panel, "changed planned arms or shuffled order")
        folder = args.out/panel
        folder.mkdir(parents=True, exist_ok=True)
        for trial in plan["trials"]:
            key = trial["key"]
            case = directory/key
            run = load(case/"run.json")
            inputs = fixture_and_release(panel, trial, run, args.inputs or args.root/"inputs")
            row = dict(panel=panel, key=key, status=run["status"], condition=trial["condition"],
                       delta_ms=trial["delta_ms"], vote_pace_ms=trial["pace_ms"])
            if run["status"] != "complete":
                row["reason"] = run.get("error")
                result.append(row)
                continue
            for category, digest in (("native", run["library_sha256"]),
                                     ("driver", run["driver_sha"]),
                                     ((trial["condition"] if trial["condition"].endswith("-stock") else "shadow"),
                                      run["binary_sha256"])):
                checked(releases.setdefault(category, digest) == digest, f"{category} changed within campaign")
            roster = run["public_keys_sha256"]
            checked(roster not in seen_rosters, "reused roster")
            seen_rosters.add(roster)
            if trial["arm"] == "B":
                verify = [ROOT/"experiments/consensus/verify_trial.py", case, inputs, args.b_checker.resolve()]
            else:
                verify = [ROOT/"experiments/iteration3/c-audit/audit.py", case/"certificates", inputs,
                          args.c_checker.resolve()]
            proc = subprocess.run([sys.executable, "-B", *verify], capture_output=True)
            if proc.returncode:
                (folder/(key + ".stderr")).write_bytes(proc.stderr)
                sys.stderr.buffer.write(proc.stderr)
                raise RuntimeError(f"signed audit failed at {panel}/{key}")
            proof = json.loads(proc.stdout)
            (folder/(key + ".json")).write_bytes(proc.stdout)
            row.update(economic.summarize(case, inputs, proof, trial))
            if panel == "capacity":
                row["verified_blocks_s_H12_H40"] = capacity_rate(case)
            row["signature_check"] = (
                proof["distinct_aggregate_signatures_verified"] if trial["arm"] == "B"
                else proof["signatures"]["qc"])
            result.append(row)
            print(f"{panel}/{key}: verified", flush=True)
    output = dict(releases=releases, complete=len(seen_rosters), trials=result)
    (args.out/"metrics.json").write_text(json.dumps(output, indent=2) + "\n")


if __name__ == "__main__":
    main()
