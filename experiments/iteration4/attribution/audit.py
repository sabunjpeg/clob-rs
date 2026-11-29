"""Reconstruct signed reports for the two implementations over each frozen attribution plan."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "experiments/consensus"))
from verify_trial import verify

PANELS = ("primary", "repeat", "capacity", "profile")


def audit_trial(data, inputs, group, panel, t, b_checker, c_checker):
    key = t["key"]
    trial = data / panel / key
    fixture = inputs / t["input"]
    run = json.loads((trial / "run.json").read_bytes())
    cfg = json.loads((fixture / "config.json").read_bytes())
    if (run["implementation"] != t["arm"] or run["condition"] != t["condition"]
            or run["input"] != cfg or cfg["seed"] != t["seed"] or cfg["heights"] != t["heights"]
            or hashlib.sha256((fixture / "manifest.json").read_bytes()).hexdigest() != cfg["manifest_sha256"]):
        raise ValueError(f"{panel}/{key}: fixture and arm binding differ")
    if run["status"] != "complete":
        raise ValueError(f"{panel}/{key}: retained incomplete trial requires a signed prefix review")
    if t["arm"] == "B":
        result = verify(trial, fixture, b_checker.resolve())
        if result["confirmed_commands"] != cfg["batch_size"] * cfg["heights"]:
            raise ValueError(f"{panel}/{key}: signed command count differs")
    elif t["arm"] == "C":
        command = [sys.executable, "-B", str(ROOT / "experiments/iteration3/c-audit/audit.py"),
                   str(trial / "certificates"), str(fixture), str(c_checker.resolve())]
        result = json.loads(subprocess.check_output(command))
        if result["manifest_sha256"] != cfg["manifest_sha256"] or result["required"] != cfg["heights"]:
            raise ValueError(f"{panel}/{key}: signed C workload differs")
    else:
        raise ValueError(f"unrecognized implementation {t['arm']}")
    dest = group / (key + ".json")
    text = json.dumps(result, indent=2) + "\n"
    if dest.exists() and json.loads(dest.read_bytes()) != result:
        raise ValueError(f"existing independent report differs for {panel}/{key}")
    if not dest.exists():
        tmp = dest.with_suffix(".tmp")
        tmp.write_text(text)
        tmp.replace(dest)
    print(f"{panel}/{key}", flush=True)


def audit(data, inputs, out, b_checker, c_checker, panels):
    failures = []
    for panel in panels:
        plan = json.loads((data / panel / "plan.json").read_bytes())
        if plan["panel"] != panel:
            raise ValueError(f"wrong panel at {panel}")
        group = out / panel
        group.mkdir(parents=True, exist_ok=True)
        for t in plan["trials"]:
            try:
                audit_trial(data, inputs, group, panel, t, b_checker, c_checker)
            except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as error:
                failures.append(f"{panel}/{t['key']}: {error}")
    if failures:
        raise RuntimeError("Signed reports could not be reproduced for:\n" + "\n".join(failures))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("data", "inputs", "out", "b_checker", "c_checker"):
        p.add_argument(key, type=Path)
    p.add_argument("--panel", choices=PANELS, action="append")
    a = p.parse_args()
    audit(a.data, a.inputs, a.out, a.b_checker, a.c_checker, a.panel or PANELS)
