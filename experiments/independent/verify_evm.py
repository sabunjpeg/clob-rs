"""Compare embedded EVM results against independent spot accounting and v1 bytes."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tempfile

from oracle import digest, encode, fixture, run, tag


def check(binary, compiled, seed, temporary):
    trace, _ = fixture(1, seed)
    rows = []
    for label, length in [("full", len(trace["batches"])), ("prefix", 25)]:
        selected = {**trace, "batches": trace["batches"][:length]}
        path = temporary / f"{seed}-{label}.json"
        path.write_bytes(encode(selected))
        batches = [[tag(0, command) for command in batch] for batch in selected["batches"]]
        genesis, state, receipts = run(selected["funding"], 1, [], batches, 1)
        result = subprocess.check_output([binary, "verify", compiled, path])
        observed = json.loads(result)
        expected = {
            "commands": len(receipts),
            "stepwise_states": len(receipts) <= 200,
            "initial_state_sha256": genesis,
            "trace_sha256": digest(selected),
            "final_state_sha256": digest(state),
            "receipts_sha256": digest(receipts),
        }
        for name, value in expected.items():
            if observed[name] != value:
                raise ValueError((seed, label, name, value, observed[name]))
        rows.append(observed)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, help="clean, built adapter checkout")
    parser.add_argument("output", type=Path, help="new JSON report")
    args = parser.parse_args()
    checkout = args.checkout.resolve()
    binary = checkout / "target/evm-build/release/clob-evm"
    compiled = checkout / "target/evm-tools/compiled.json"
    revision = subprocess.check_output(["git", "-C", checkout, "rev-parse", "HEAD"], text=True).strip()
    if subprocess.check_output(["git", "-C", checkout, "status", "--porcelain"]):
        raise ValueError("run verification from a clean source checkout")
    report = {"revision": revision, "exe_sha256": sha256(binary.read_bytes()).hexdigest(), "rows": []}
    with args.output.open("x") as output, tempfile.TemporaryDirectory() as temporary:
        try:
            for seed in (241, 9907, 95811):
                report["rows"].extend(check(binary, compiled, seed, Path(temporary)))
            report["status"] = "complete"
        except Exception as exc:
            report.update(status="failed", error=str(exc))
            raise
        finally:
            json.dump(report, output, indent=2)
            output.write("\n")


if __name__ == "__main__":
    main()
