"""Check release entry points against v1 evidence. Run from the repository root."""
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

FIXTURE = Path("crates/clob-rs-workload/tests/fixtures/edge-v1.json")


def build_binary():
    build = subprocess.check_output([
        "cargo", "build", "--release", "--locked", "--message-format=json", "-p", "clob-rs-bench"
    ], text=True)
    for event in map(json.loads, build.splitlines()):
        if event["reason"] == "compiler-artifact" and event["target"]["name"] == "clob-rs-bench":
            if event["executable"]:
                return Path(event["executable"])
    raise RuntimeError("Cargo did not report the benchmark executable")


def check(binary, config, expected_error=None):
    call = subprocess.run(
        [binary, "--config", config], capture_output=True, text=True, check=False
    )
    if not call.stdout.startswith("Saved "):
        raise RuntimeError(call.stderr)
    report_path = Path(call.stdout.removeprefix("Saved ").strip())
    report = json.loads(report_path.read_bytes())
    status = json.loads(report_path.with_name("status.json").read_bytes())
    assert report["run_id"] == report_path.parent.name
    assert report["config_sha256"] == hashlib.sha256(config.read_bytes()).hexdigest()
    assert report["config"] == json.loads(config.read_bytes())
    if "trace" in report["config"]:
        original = (config.parent / report["config"]["trace"]).read_bytes()
        archived = report["supplied_input"]
        assert report_path.with_name(archived["trace"]).read_bytes() == original
        assert archived["trace_sha256"] == hashlib.sha256(original).hexdigest()
    if expected_error is not None:
        assert call.returncode != 0
        assert status["status"] == report["status"] == "failed"
        assert expected_error in report["error"] == status["error"]
        assert status.get("seed") == report.get("failed_seed")
        print(f"{report_path}: rejected {expected_error}")
        return None
    call.check_returncode()
    assert status["status"] == report["status"] == "complete"
    assert report["format_version"] == 2 and report["latency_samples"] == 0
    seed, = report["seeds"]
    input_bytes = report_path.with_name(seed["trace"]).read_bytes()
    assert hashlib.sha256(input_bytes).hexdigest() == seed["trace_sha256"]
    assert len(seed["runs"]) == report["config"]["repetitions"]
    assert all(r["post_run_invariants_passed"] for r in seed["runs"])
    print(f"{report_path}: completed {config.name} seed {seed['seed']}")
    return seed


def check_archives(binary, directory):
    for name in ("native-smoke", "cancel-heavy"):
        archived = Path("results/examples") / name
        reference, = json.loads((archived / "run.json").read_bytes())["seeds"]
        trace = directory / "input.json"
        trace.write_bytes(gzip.decompress((archived / (reference["trace"] + ".gz")).read_bytes()))
        config = directory / "supplied.json"
        config.write_text(json.dumps({"trace": trace.name, "warmups": 1, "repetitions": 3}))
        for path in (Path("experiments") / (name + ".json"), config):
            checked = check(binary, path)
            for key in ("seed", "trace_sha256", "initial_state_sha256", "policy"):
                assert checked[key] == reference[key], key
            for run in checked["runs"]:
                for key in ("counts", "final_state_sha256", "receipts_sha256", "final_resting_orders"):
                    assert run[key] == reference["runs"][0][key], key


def check_edge(binary, directory):
    checked = check(binary, Path("experiments/edge-replay.json"))
    assert checked["trace_sha256"] == hashlib.sha256(FIXTURE.read_bytes()).hexdigest()
    for run in checked["runs"]:
        assert run["counts"]["completed_commands"] == 6
        assert run["final_state_sha256"] == "8d502c9ebd387b4d0ba1d243ab100666055f67534021581ef73e4eaab6fa8cda"
        assert run["receipts_sha256"] == "7bd8048ce10076267f3ba39400a57f92cfd51f8ea5dd36ee9fd0f0a7bcdeebf1"
    bad = directory / "bad.json"
    config = directory / "bad-config.json"
    config.write_text(json.dumps({"trace": bad.name, "warmups": 1, "repetitions": 1}))
    bad.write_bytes(FIXTURE.read_bytes() + b"\n")
    check(binary, config, "canonical trace bytes")
    trace = json.loads(FIXTURE.read_bytes())
    trace["initial_state_sha256"] = "0" * 64
    bad.write_text(json.dumps(trace, separators=(",", ":")))
    check(binary, config, "initial state digest mismatch")
    bad.write_bytes(FIXTURE.read_bytes()[:-1])
    check(binary, config, "EOF")


if __name__ == "__main__":
    binary = build_binary()
    with TemporaryDirectory() as temp:
        check_archives(binary, Path(temp))
        check_edge(binary, Path(temp))
