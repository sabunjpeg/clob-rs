"""Check full v2 snapshot and every canonical receipt for all scheduler methods."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tempfile

from oracle import digest, encode, fixture


def check(binary, seed, temporary, rows):
    trace, expected = fixture(2, seed)
    path = temporary / f"{seed}.json"
    path.write_bytes(encode(trace))
    for method in ["seq", "static", "occ", "dag", "dag-empty-hints"]:
        for workers in ([1] if method == "seq" else [1, 2, 4]):
            arguments = [binary, "replay", path, method, str(workers)]
            observed = json.loads(subprocess.check_output(arguments))
            if observed["receipts"] != expected["receipts"]:
                raise ValueError((seed, method, workers, "ordered receipts differ"))
            if observed["state"] != expected["state"]:
                raise ValueError((seed, method, workers, "full state differs"))
            rows.append({
                "method": method, "workers": workers, "seed": seed,
                "trace": digest(trace), "state": digest(expected["state"]),
                "receipts": digest(expected["receipts"]), "n": len(observed["receipts"]),
                "stats": observed["stats"],
            })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, help="clean, built scheduler checkout")
    parser.add_argument("output", type=Path, help="new JSON report")
    args = parser.parse_args()
    checkout = args.checkout.resolve()
    binary = checkout / "experiments/scheduling/target/release/clob-schedule"
    revision = subprocess.check_output(["git", "-C", checkout, "rev-parse", "HEAD"], text=True).strip()
    if subprocess.check_output(["git", "-C", checkout, "status", "--porcelain"]):
        raise ValueError("run verification from a clean source checkout")
    report = {"revision": revision, "exe_sha256": sha256(binary.read_bytes()).hexdigest(), "rows": []}
    with args.output.open("x") as output, tempfile.TemporaryDirectory() as temporary:
        try:
            for seed in (241, 9907, 95811):
                check(binary, seed, Path(temporary), report["rows"])
            report["status"] = "complete"
        except Exception as exc:
            report.update(status="failed", error=str(exc))
            raise
        finally:
            json.dump(report, output, indent=2)
            output.write("\n")


if __name__ == "__main__":
    main()
