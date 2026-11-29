"""Prepare deterministic inputs and measure the RQ1 sequential development panel."""
import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import sys


MATRIX = Path(__file__).with_name("matrix.json")
IDENTITY = ("seed", "commands", "trace_sha256", "init_code_sha256", "initial_state_sha256",
            "final_state_sha256", "receipts_sha256", "accepted_placements", "successful_cancels",
            "rejected", "fills")


def save(path, obj):
    path.write_text(json.dumps(obj, indent=2) + "\n")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()


def prepare(repo, out, matrix):
    binary = repo / "target/release/clob-rs-bench"
    traces = {}
    for profile, (depth, passive, cancel, aggressive) in matrix["profiles"].items():
        config = out / f"{profile}.json"
        save(config, dict(seeds=matrix["seeds"], warmups=1, repetitions=1, profile=dict(
            operations=matrix["commands"], batch_size=matrix["batch_size"], initial_book_size=depth,
            mix_percent=dict(passive=passive, cancel=cancel, aggressive=aggressive))))
        call = subprocess.run([binary, "--config", config], cwd=repo, capture_output=True, text=True)
        if call.returncode:
            raise RuntimeError(call.stderr)
        report_path = repo / call.stdout.strip().removeprefix("Saved ")
        report = json.loads(report_path.read_bytes())
        for seed in report["seeds"]:
            raw = (report_path.parent / seed["trace"]).read_bytes()
            if hashlib.sha256(raw).hexdigest() != seed["trace_sha256"]:
                raise ValueError("Generator returned inconsistent trace digest")
            if seed["seed"] == 41 and profile in ("balanced", "cancel-heavy"):
                archived = "native-smoke" if profile == "balanced" else profile
                example = repo / "results/examples" / archived / "trace-41.json.gz"
                if raw != gzip.decompress(example.read_bytes()):
                    raise ValueError("Regenerated trace differs from v1 archive")
            filename = f"{profile}-{seed['seed']}.json"
            (out / filename).write_bytes(raw)
            traces[filename] = {"sha256": seed["trace_sha256"], "config_sha256": digest(config),
                                "profile": report["config"]["profile"], "seed": seed["seed"],
                                "initial_state_sha256": seed["initial_state_sha256"],
                                "final_state_sha256": seed["runs"][0]["final_state_sha256"],
                                "receipts_sha256": seed["runs"][0]["receipts_sha256"]}
    save(out / "inputs.json", dict(generator_sha=git(repo, "rev-parse", "HEAD"),
                                   matrix_sha256=digest(MATRIX), traces=traces))


def experiment(repo, inputs, out, matrix):
    input_manifest = json.loads((inputs / "inputs.json").read_bytes())
    if input_manifest["matrix_sha256"] != digest(MATRIX):
        raise ValueError("Input matrix differs from the frozen panel")
    binary = repo / "target/evm-build/release/clob-evm"
    compiled = repo / "target/evm-tools/compiled.json"
    revision = git(repo, "rev-parse", "HEAD")
    manifest = dict(status="incomplete", panel="RQ1 sequential", issue=17,
                    command=sys.argv, source_sha=revision, source_dirty=git(repo, "status", "--porcelain"),
                    runner_sha=git(MATRIX.parent, "rev-parse", "HEAD"), matrix=matrix,
                    input_manifest_sha256=digest(inputs / "inputs.json"),
                    started_utc=datetime.now(timezone.utc).isoformat(), matrix_sha256=digest(MATRIX),
                    compiled_sha256=digest(compiled), binary_sha256=digest(binary),
                    kernel=platform.release(), python=platform.python_version(),
                    cpu_model=next(x.split(":",1)[1].strip() for x in Path("/proc/cpuinfo").read_text().splitlines() if x.startswith("model name")),
                    affinity=sorted(os.sched_getaffinity(0)),
                    limits={name:(Path("/sys/fs/cgroup")/name).read_text().strip()
                            for name in ("cpu.max","memory.max")},
                    rustc=subprocess.check_output(["rustc","-Vv"], cwd=repo,text=True).strip())
    save(out / "manifest.json", manifest)
    rng = random.Random(matrix["order_seed"])
    pairs = [(p,s) for p in matrix["profiles"] for s in matrix["seeds"]]
    rng.shuffle(pairs)
    try:
        if manifest["source_dirty"]:
            raise ValueError("Measure from a clean source checkout")
        with (out / "raw.jsonl").open("x") as raw:
            for index, (profile, seed) in enumerate(pairs):
                file = inputs / f"{profile}-{seed}.json"
                expected_sha = digest(file)
                pinned = input_manifest["traces"][file.name]
                config_file = inputs / f"{profile}.json"
                depth, passive, cancel, aggressive = matrix["profiles"][profile]
                expected_profile = dict(operations=matrix["commands"], batch_size=matrix["batch_size"],
                                        initial_book_size=depth,
                                        mix_percent=dict(passive=passive, cancel=cancel, aggressive=aggressive))
                if (pinned["sha256"] != expected_sha or pinned["seed"] != seed
                        or pinned["profile"] != expected_profile
                        or pinned["config_sha256"] != digest(config_file)):
                    raise ValueError(f"Input differs from its frozen profile: {file}")
                order = ["native","evm"]
                rng.shuffle(order)
                reference = None
                for phase, method in ([("verify", "verify")] + [("warmup", m) for m in reversed(order)]
                                      + [("measure", m) for m in order]):
                    call = subprocess.run([binary, method, compiled, file], capture_output=True, text=True)
                    row = dict(index=index, scenario=profile, seed=seed, phase=phase, method=method,
                               argv=call.args, exit_code=call.returncode, stderr=call.stderr,
                               trace_sha256=expected_sha)
                    row["argv"] = list(map(str,row["argv"]))
                    try:
                        obs = json.loads(call.stdout)
                    except json.JSONDecodeError:
                        obs = None
                        row["stdout"] = call.stdout
                    row["observation"] = obs
                    raw.write(json.dumps(row) + "\n")
                    raw.flush()
                    call.check_returncode()
                    if not obs or obs["trace_sha256"] != expected_sha or obs["seed"] != seed:
                        raise ValueError("Input or seed mismatch")
                    if obs["commands"] != matrix["commands"] or any(
                            obs[k] != pinned[k] for k in ("initial_state_sha256","final_state_sha256","receipts_sha256")):
                        raise ValueError("Run or replay disagrees with frozen generator evidence")
                    if method == "verify":
                        reference = obs
                    else:
                        if any(obs[k] != reference[k] for k in IDENTITY):
                            raise ValueError(f"Pair disagrees with verified reference: {profile}/{seed}/{method}")
                        if method == "evm" and obs["gas_used"] != reference["gas_used"]:
                            raise ValueError("Gas differed from verified execution")
                        if obs["elapsed_ns"] <= 0 or len(obs["batches_ns"]) != (
                            matrix["commands"] + matrix["batch_size"] - 1) // matrix["batch_size"]:
                            raise ValueError("Incomplete measurement")
        manifest["status"] = "complete"
    except Exception as err:
        manifest.update(status="failed", error=str(err))
        raise
    finally:
        manifest["finished_utc"] = datetime.now(timezone.utc).isoformat()
        save(out / "manifest.json", manifest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["prepare","measure"])
    parser.add_argument("repo", type=Path, help="clean source checkout containing the built release binaries")
    parser.add_argument("inputs", type=Path)
    parser.add_argument("out", type=Path, nargs="?")
    args = parser.parse_args()
    matrix = json.loads(MATRIX.read_bytes())
    if args.mode == "prepare":
        args.inputs.mkdir(parents=True, exist_ok=False)
        prepare(args.repo.resolve(), args.inputs.resolve(), matrix)
    elif args.out is None:
        parser.error("measure requires a fresh output directory")
    else:
        args.out.mkdir(parents=True, exist_ok=False)
        experiment(args.repo.resolve(), args.inputs.resolve(), args.out.resolve(), matrix)


if __name__ == "__main__":
    main()
