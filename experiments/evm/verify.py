"""Run both implementations against public v1 fixtures and generated rejection cases."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

BINARY = "target/evm-build/release/clob-evm"
ARTIFACT = "target/evm-tools/compiled.json"
SOLAR = "target/evm-tools/solar-x86_64-unknown-linux-gnu/solar"
EDGE = "crates/clob-rs-workload/tests/fixtures/edge-v1.json"


def run(*args):
    return subprocess.check_output(args).decode().strip()


def cgroup_limit(name):
    try:
        return (Path("/sys/fs/cgroup") / name).read_text().strip()
    except FileNotFoundError:
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("choose a new output file to preserve previous observations")
    artifact = json.loads(Path(ARTIFACT).read_text())["contracts"]["experiments/evm/Exchange.sol:Exchange"]
    report = {
        "format_version": 1,
        "status": "incomplete",
        "panel": "RQ1 correctness",
        "issues": [11, 12, 13, 14],
        "command": [sys.executable, *sys.argv],
        "git_sha": run("git", "rev-parse", "HEAD"),
        "git_status": run("git", "status", "--porcelain", "--untracked-files=normal"),
        "rustc": run("rustc", "-Vv"),
        "solar": run(SOLAR, "--version"),
        "revm": "19.7.0",
        "fork": "Cancun",
        "python": platform.python_version(),
        "platform": platform.platform(),
        "cpu_quota": cgroup_limit("cpu.max"),
        "memory_limit_bytes": cgroup_limit("memory.max"),
        "cpus_allowed": sorted(os.sched_getaffinity(0)),
        "contract_source_sha256": hashlib.sha256(Path("experiments/evm/Exchange.sol").read_bytes()).hexdigest(),
        "init_code_bytes": len(bytes.fromhex(artifact["bin"])),
        "runtime_bytes": len(bytes.fromhex(artifact["bin-runtime"])),
        "runtime_sha256": hashlib.sha256(bytes.fromhex(artifact["bin-runtime"])).hexdigest(),
        "adapter_lock_sha256": hashlib.sha256(Path("experiments/evm/Cargo.lock").read_bytes()).hexdigest(),
        "observations": [],
    }

    def save():
        args.output.write_text(json.dumps(report, indent=2) + "\n")

    def observe(label, path, expected=None):
        obs = json.loads(run(BINARY, "verify", ARTIFACT, str(path)))
        if obs["trace_sha256"] != hashlib.sha256(Path(path).read_bytes()).hexdigest():
            raise ValueError(f"input digest mismatch for {label}")
        if expected is not None:
            for field, value in expected.items():
                if obs[field] != value:
                    raise ValueError(f"{label}: {field} differs from archived v1 digest")
        report["observations"].append({"input": label, **obs})
        save()

    save()
    try:
        # Hand-calculated v1 expectations in clob-rs-workload/tests/traces.rs.
        observe(EDGE, EDGE, {
            "trace_sha256": "d7f73df56edf51fa41e79fd1a716198fd4ddf4958d6d4e61535c4e8564597180",
            "final_state_sha256": "8d502c9ebd387b4d0ba1d243ab100666055f67534021581ef73e4eaab6fa8cda",
            "receipts_sha256": "7bd8048ce10076267f3ba39400a57f92cfd51f8ea5dd36ee9fd0f0a7bcdeebf1",
        })
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "trace.json"
            for profile in ["native-smoke", "cancel-heavy"]:
                root = Path("results/examples") / profile
                archived = json.loads((root / "run.json").read_text())["seeds"][0]
                archive = root / "trace-41.json.gz"
                path.write_bytes(gzip.decompress(archive.read_bytes()))
                expected = {k: archived[k] for k in ("trace_sha256", "initial_state_sha256")}
                expected.update({k: archived["runs"][0][k] for k in ("final_state_sha256", "receipts_sha256")})
                observe(str(archive), path, expected)
            for seed in [0, 1, 2, 3, 7, 41, 109, 457]:
                path.write_bytes(subprocess.check_output([BINARY, "edges", str(seed)]))
                observe(f"edges {seed}", path)
        report["status"] = "complete"
    except Exception as exc:
        report.update(status="failed", error=str(exc))
        raise
    finally:
        save()


if __name__ == "__main__":
    main()
