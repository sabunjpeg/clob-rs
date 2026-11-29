"""Compare real multi-book EVM output and state with the native scheduling oracle."""
import argparse
import copy
import hashlib
import json
import os
import platform
from pathlib import Path
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
from adapter import prepare, snapshot, receipts

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "experiments/scheduling"))
from generate import SEEDS, SCENARIOS, write_trace

VM = ROOT / "target/evm-build/release/examples/market_replay"
ORACLE = ROOT / "experiments/scheduling/target/release/clob-schedule"
COMPILED = ROOT / "target/evm-tools/v2/compiled.json"


def digest(obj):
    return hashlib.sha256(json.dumps(obj, separators=(",", ":")).encode()).hexdigest()


def compare(path, contract, tmp):
    trace = json.loads(path.read_bytes())
    prepared = prepare(trace, contract)
    groups = [{"calls": prepared["setup"], "query": False}, {"calls": prepared["queries"], "query": True}]
    groups.extend({"calls": calls, "query": False} for calls in prepared["batches"])
    groups.append({"calls": prepared["queries"], "query": True})
    prog = tmp / "envelope.json"
    prog.write_text(json.dumps({"creation": prepared["creation"], "runtime": prepared["runtime"], "groups": groups}))
    lines = subprocess.check_output([VM, prog]).splitlines()
    result = [json.loads(line) for line in lines]
    if len(result) != len(groups) or any(len(a) != len(b["calls"]) for a, b in zip(result, groups)):
        raise ValueError("incomplete EVM responses")
    if any(not r["ok"] for r in result[0]):
        raise ValueError("rejected genesis transaction")
    initial = snapshot(trace, result[1])
    state = snapshot(trace, result[-1])
    vm_rows = [row for b in result[2:-1] for row in b]
    outcomes = receipts(trace, vm_rows)
    ref = json.loads(subprocess.check_output([ORACLE, "replay", path, "seq", "1"]))
    if ref["initial_state_sha256"] != digest(initial) or ref["state"] != state or ref["receipts"] != outcomes:
        raise ValueError(f"native and EVM disagree on {path.name}")
    if ref["state_sha256"] != digest(state) or ref["receipts_sha256"] != digest(outcomes):
        raise ValueError(f"canonical v2 serialization mismatch on {path.name}")
    return {k: ref[k] for k in ("trace_sha256", "initial_state_sha256", "state_sha256", "receipts_sha256", "counts", "seed")} | {
        "commands": len(outcomes), "gas_used": sum(r["gas"] for r in vm_rows), "markets": trace["markets"]}


def cgroup_limit(name):
    try:
        return (Path("/sys/fs/cgroup") / name).read_text().strip()
    except FileNotFoundError:
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--extra", nargs="*", type=Path, default=[])
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    contract = next(a for name, a in json.loads(COMPILED.read_text())["contracts"].items() if name.endswith(":ExchangeV2"))
    raw = {
        "status": "incomplete", "issues": [14, 15, 17], "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "git_status": subprocess.check_output(["git", "status", "--porcelain"], text=True).strip(),
        "command": sys.argv, "fork": "Cancun", "revm": "19.7.0",
        "platform": platform.platform(), "python": platform.python_version(), "affinity": sorted(os.sched_getaffinity(0)),
        "rustc": subprocess.check_output(["rustc", "-Vv"], text=True).strip(),
        "solar": subprocess.check_output([ROOT / "target/evm-tools/solar-x86_64-unknown-linux-gnu/solar", "--version"], text=True).strip(),
        "cpu_quota": cgroup_limit("cpu.max"),
        "memory_limit_bytes": cgroup_limit("memory.max"),
        "init_code_sha256": hashlib.sha256(bytes.fromhex(contract["bin"])).hexdigest(), "runtime_sha256": hashlib.sha256(bytes.fromhex(contract["bin-runtime"])).hexdigest(),
        "vm_binary_sha256": hashlib.sha256(VM.read_bytes()).hexdigest(),
        "oracle_binary_sha256": hashlib.sha256(ORACLE.read_bytes()).hexdigest(), "observations": [],
    }
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        try:
            for scenario in SCENARIOS:
                for seed in SEEDS:
                    path = tmp / f"{scenario}-{seed}.json"
                    write_trace(path, scenario, seed)
                    raw["observations"].append({"input": path.name, **compare(path, contract, tmp)})
            directed = json.loads((Path(__file__).parent / "shared-collateral.json").read_bytes())
            # Both admission paths must reject JSON booleans wherever an integer is required.
            controls = []
            for path_keys in (("seed",), ("version",), ("markets",), ("funding", 0, "owner"),
                              ("funding", 0, "base"), ("funding", 0, "quote"), ("initial", 0, "market"),
                              *(("initial", 0, "command", "Place", k) for k in ("id", "owner", "price", "quantity")),
                              ("batches", 0, 1, "command", "Cancel", "id")):
                invalid = copy.deepcopy(directed)
                parent = invalid
                for key in path_keys[:-1]:
                    parent = parent[key]
                parent[path_keys[-1]] = True
                try:
                    prepare(invalid, contract)
                except ValueError:
                    pass
                else:
                    raise ValueError(f"adapter admitted boolean at {path_keys}")
                bad_path = tmp / "invalid.json"
                bad_path.write_text(json.dumps(invalid))
                rejected = subprocess.run([ORACLE, "replay", bad_path, "seq", "1"], capture_output=True)
                if not rejected.returncode:
                    raise ValueError(f"native admitted boolean at {path_keys}")
                controls.append(list(path_keys))
            raw["rejected_boolean_fields"] = controls
            for length in range(1, len(directed["batches"]) + 1):
                path = tmp / f"shared-collateral-prefix-{length}.json"
                path.write_text(json.dumps({**directed, "batches": directed["batches"][:length]}, separators=(",", ":")))
                raw["observations"].append({"input": path.name, **compare(path, contract, tmp)})
            for path in args.extra:
                raw["observations"].append({"input": path.name, **compare(path, contract, tmp)})
            raw["status"] = "complete"
        except Exception as e:
            raw.update(status="failed", error=str(e))
            raise
        finally:
            args.output.write_text(json.dumps(raw, indent=2) + "\n")


if __name__ == "__main__":
    main()
