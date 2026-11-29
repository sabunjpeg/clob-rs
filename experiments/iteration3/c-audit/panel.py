"""Audit every completed C trial in one recorded trial group, matching inputs by digest."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trials", type=Path)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("bls_checker", type=Path)
    args = parser.parse_args()
    candidates = [args.inputs / "manifest.json", *args.inputs.glob("*/manifest.json")]
    manifests = {sha256(p.read_bytes()).hexdigest(): p.parent for p in candidates if p.is_file()}
    args.output.mkdir(parents=True, exist_ok=True)
    audited = 0
    for trial in sorted(args.trials.iterdir()):
        for filename in ("run.json", "diagnostic.json"):
            path = trial / filename
            if not path.exists():
                continue
            report = json.loads(path.read_bytes())
            if report.get("arm", report.get("implementation")) != "C":
                continue
            if report["status"] != "complete":
                print(f"{trial.name}: censored, status {report['status']}", file=sys.stderr)
                continue
            target = args.output / (trial.name + ".json")
            command = [
                sys.executable,
                "-B",
                str(Path(__file__).with_name("audit.py")),
                str(trial / "certificates"),
                str(manifests[report["input"]["manifest_sha256"]]),
                str(args.bls_checker),
            ]
            result = subprocess.run(command, check=True, stdout=subprocess.PIPE)
            json.loads(result.stdout)
            scratch = target.with_suffix(".tmp")
            scratch.write_bytes(result.stdout)
            scratch.replace(target)
            print(trial.name, flush=True)
            audited += 1
    if not audited:
        raise ValueError("no completed C trials found")


if __name__ == "__main__":
    main()
