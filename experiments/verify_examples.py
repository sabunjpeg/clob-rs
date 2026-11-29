"""From the repository root: python3 experiments/verify_examples.py."""

import gzip
import hashlib
import json
import math
from pathlib import Path
import subprocess
import tempfile


def verify(profile):
    directory = Path("results/examples") / profile
    report = json.loads((directory / "run.json").read_bytes())
    config = json.loads(Path(f"experiments/{profile}.json").read_bytes())
    assert report["status"] == "complete" and report["config"] == config
    assert [s["seed"] for s in report["seeds"]] == config["seeds"]
    for seed in report["seeds"]:
        raw = gzip.decompress((directory / (seed["trace"] + ".gz")).read_bytes())
        assert hashlib.sha256(raw).hexdigest() == seed["trace_sha256"]
        with tempfile.TemporaryDirectory() as temp:
            trace_path = Path(temp) / "trace.json"
            trace_path.write_bytes(raw)
            replay = subprocess.check_output([
                "cargo", "run", "--release", "--locked", "-p", "clob-rs-bench",
                "--", "--replay", str(trace_path),
            ])
        result = json.loads(replay)
        assert result["trace_sha256"] == seed["trace_sha256"]
        assert result["initial_state_sha256"] == seed["initial_state_sha256"]
        assert result["invariants_passed"]
        runs = seed["runs"]
        assert len(runs) == config["repetitions"]
        assert seed["untimed_warmups"] == config["warmups"]
        for run in runs:
            assert run["post_run_invariants_passed"]
            for key in ("counts", "final_state_sha256", "receipts_sha256", "final_resting_orders"):
                assert result[key] == run[key], key
            counts = run["counts"]
            assert counts["completed_commands"] == config["profile"]["operations"]
            for rate, count in (("attempted", "attempted"), ("accepted", "successful")):
                actual = counts[f"{count}_commands"] * 1e9 / run["elapsed_ns"]
                assert math.isclose(run[f"{rate}_commands_per_second"], actual)
        total_ns = sum(r["elapsed_ns"] for r in runs)
        assert total_ns == seed["summary"]["total_elapsed_ns"]
        for rate, count in (("attempted", "attempted"), ("accepted", "successful")):
            total = sum(r["counts"][f"{count}_commands"] for r in runs)
            assert math.isclose(seed["summary"][f"pooled_{rate}_commands_per_second"], total * 1e9 / total_ns)
        print(f"{profile} seed {seed['seed']}: archived input, replay, counts and rates agree")


if __name__ == "__main__":
    for name in ("native-smoke", "cancel-heavy"):
        verify(name)
